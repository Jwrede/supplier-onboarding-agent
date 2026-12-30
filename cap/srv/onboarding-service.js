// ERP side of supplier onboarding: bank account and duplicate checks, the gate, and the approval rules.
// They hold for every caller, so neither the agent nor anyone with its credentials can bypass them by
// calling the OData API directly.
const cds = require('@sap/cds')

// IBAN lengths (SWIFT IBAN registry) for the countries the suppliers and the test mails use
const IBAN_LENGTH = {
  AE: 23, AT: 20, BE: 16, BG: 22, CH: 21, CY: 28, CZ: 24, DE: 22, DK: 18, EE: 20, ES: 24, FI: 18, FR: 27,
  GB: 22, GR: 27, HR: 21, HU: 28, IE: 22, IT: 27, LT: 20, LU: 20, LV: 21, MT: 31, NL: 18, PL: 28, PT: 25,
  RO: 24, SE: 24, SI: 19, SK: 24, TR: 26
}
// flags that block approval completely; every other flag except INFO needs a second approver
const REJECT = new Set(['sanctions_hit', 'vat_invalid', 'iban_invalid', 'iban_on_other_supplier'])
const INFO = new Set(['lei_missing'])
const REGISTRY_FLAGS = new Set([
  'vat_missing', 'vat_country_mismatch', 'vat_invalid', 'vat_not_eu', 'vat_unverified', 'vat_name_mismatch',
  'vat_name_not_disclosed', 'lei_missing', 'lei_unverified', 'lei_not_found', 'lei_name_mismatch',
  'lei_country_mismatch', 'lei_inactive', 'sanctions_hit', 'freemail_contact'
])

const normIban = s => (s || '').replace(/[\s-]/g, '').toUpperCase()
const normVat = s => {
  const v = (s || '').replace(/[^A-Za-z0-9]/g, '').toUpperCase()
  return v.startsWith('GR') ? 'EL' + v.slice(2) : v
}

// ISO 7064 MOD 97-10 over the rearranged IBAN
function ibanChecksumOk(iban) {
  const r = iban.slice(4) + iban.slice(0, 4)
  let rem = 0
  for (const ch of r) {
    const v = /[A-Z]/.test(ch) ? String(ch.charCodeAt(0) - 55) : ch
    for (const d of v) rem = (rem * 10 + Number(d)) % 97
  }
  return rem === 1
}

function ibanValid(iban) {
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]+$/.test(iban)) return 'format'
  const len = IBAN_LENGTH[iban.slice(0, 2)]
  if (!len) return 'unknown country'
  if (iban.length !== len) return `length ${iban.length}, expected ${len}`
  if (!ibanChecksumOk(iban)) return 'check digits'
  return null
}

function gateOf(flags) {
  if (flags.some(f => REJECT.has(f))) return 'reject'
  if (flags.some(f => !INFO.has(f))) return 'review'
  return 'clean'
}

async function erpChecks(db, d) {
  const flags = [], evidence = {}
  const iban = normIban(d.iban)
  if (!iban) flags.push('iban_missing')
  else if (ibanValid(iban)) { flags.push('iban_invalid'); evidence.iban = ibanValid(iban) }
  else {
    if (d.country && iban.slice(0, 2) !== d.country.toUpperCase()) flags.push('iban_country_mismatch')
    const other = await SELECT.from(db.Suppliers).columns('ID', 'name').where({ iban })
    if (other.length) { flags.push('iban_on_other_supplier'); evidence.erp_iban = other }
  }
  const vat = normVat(d.vatId)
  if (vat) {
    const all = await SELECT.from(db.Suppliers).columns('ID', 'name', 'vatId')
    const same = all.filter(s => normVat(s.vatId) === vat).map(s => ({ ID: s.ID, name: s.name }))
    if (same.length) { flags.push('vat_exists'); evidence.erp_vat = same }
  }
  return { flags, evidence, iban, vat }
}

module.exports = class OnboardingService extends cds.ApplicationService {
  init() {
    const db = cds.entities('soa')
    const log = (request_ID, user, event, detail) =>
      INSERT.into(db.OnboardingLog).entries({ ID: cds.utils.uuid(), request_ID, at: new Date().toISOString(), user, event, detail })

    this.on('submitRequest', async req => {
      const d = req.data
      if (!d.mailId) return req.reject(400, 'mailId is required')
      if (!d.legalName) return req.reject(400, 'legalName is required')
      const dup = await SELECT.one.from(db.OnboardingRequests).where({ mailId: d.mailId })
      if (dup) return req.reject(409, `mail ${d.mailId} already has request ${dup.ID} (status ${dup.status})`)
      const reg = (d.registryFlags || '').split(',').map(s => s.trim()).filter(Boolean)
      const unknown = reg.filter(f => !REGISTRY_FLAGS.has(f))
      if (unknown.length) return req.reject(400, `unknown registry flags: ${unknown.join(', ')}`)
      let evidence = {}
      try { evidence = d.evidence ? JSON.parse(d.evidence) : {} } catch { return req.reject(400, 'evidence must be JSON') }
      const erp = await erpChecks(db, d)
      const flags = [...reg, ...erp.flags]
      const ID = cds.utils.uuid()
      await INSERT.into(db.OnboardingRequests).entries({
        ID, mailId: d.mailId, fromAddress: d.fromAddress, legalName: d.legalName, country: (d.country || '').toUpperCase() || null,
        vatId: erp.vat || null, lei: (d.lei || '').toUpperCase() || null, iban: erp.iban || null, contactEmail: d.contactEmail || null,
        flags: flags.join(','), evidence: JSON.stringify({ ...evidence, ...erp.evidence }), gate: gateOf(flags),
        agentRisk: d.agentRisk || null, agentReasons: d.agentReasons || null, status: 'submitted',
        createdBy: req.user.id, createdAt: new Date().toISOString()
      })
      await log(ID, req.user.id, 'submitted', `gate ${gateOf(flags)}; flags ${flags.join(',') || '-'}`)
      return SELECT.one.from(db.OnboardingRequests).where({ ID })
    })

    this.on('decide', 'OnboardingRequests', async req => {
      const p = req.params[0]
      const ID = typeof p === 'object' ? p.ID : p
      const r = await SELECT.one.from(db.OnboardingRequests).where({ ID })
      if (!r) return req.reject(404, `request ${ID} not found`)
      const { decision, note } = req.data
      if (!['approve', 'reject'].includes(decision)) return req.reject(400, 'decision must be approve or reject')
      if (['approved', 'rejected'].includes(r.status)) return req.reject(409, `request ${r.ID} is already ${r.status}`)
      const user = req.user.id, now = new Date().toISOString()
      if (decision === 'reject') {
        if (!note) return req.reject(400, 'a note is required')
        await UPDATE(db.OnboardingRequests, r.ID).with({ status: 'rejected', decidedBy: user, decidedAt: now, decisionNote: note })
        await log(r.ID, user, 'rejected', note)
        return SELECT.one.from(db.OnboardingRequests).where({ ID: r.ID })
      }
      if (r.gate === 'reject') return req.reject(409, `request ${r.ID} has blocking flags (${r.flags}); it cannot be approved`)
      // duplicates are checked again: another request may have been approved since this one was submitted
      const again = await erpChecks(db, r)
      const blocking = again.flags.filter(f => REJECT.has(f) || f === 'vat_exists')
      if (blocking.length) return req.reject(409, `master data changed since submission: ${blocking.join(', ')}`)
      if (r.gate === 'review') {
        if (!note) return req.reject(400, `request ${r.ID} has flags (${r.flags}); approval needs a note on how they were cleared`)
        if (r.status === 'submitted') {
          await UPDATE(db.OnboardingRequests, r.ID).with({ status: 'first_approval', firstApprover: user, firstNote: note })
          await log(r.ID, user, 'first_approval', note)
          return SELECT.one.from(db.OnboardingRequests).where({ ID: r.ID })
        }
        if (r.firstApprover === user) return req.reject(403, 'four-eyes rule: the second approval must come from a different person')
      }
      const n = await SELECT.one.from(db.Suppliers).columns('count(*) as n')
      const supplierId = `S${2001 + Number(n.n)}`
      await INSERT.into(db.Suppliers).entries({ ID: supplierId, name: r.legalName, country: r.country, vatId: r.vatId, iban: r.iban, status: 'active' })
      await UPDATE(db.OnboardingRequests, r.ID).with({ status: 'approved', decidedBy: user, decidedAt: now, decisionNote: note || null, supplier_ID: supplierId })
      await log(r.ID, user, 'approved', `supplier ${supplierId}${note ? '; ' + note : ''}`)
      return SELECT.one.from(db.OnboardingRequests).where({ ID: r.ID })
    })

    return super.init()
  }
}

module.exports.ibanValid = ibanValid
module.exports.gateOf = gateOf
