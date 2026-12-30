using soa as db from '../db/schema';

// OData V4 service at /odata/v4/onboarding. The ERP owns the gate and the approval rules:
//   OnboardingAgent : read the supplier directory (name, country, VAT number; no bank data) and its own
//                     requests; submit a registration with the registry flags. It cannot approve.
//   Approver        : read everything; approve or reject. 'clean' needs one approver, 'review' needs a
//                     note and a second, different approver, 'reject' cannot be approved at all.
@requires: 'authenticated-user'
service OnboardingService @(path: '/odata/v4/onboarding') {

  @readonly @restrict: [{ grant: 'READ', to: ['OnboardingAgent', 'Approver'] }]
  entity SupplierDirectory as projection on db.Suppliers { ID, name, country, vatId, status };

  @readonly @restrict: [{ grant: 'READ', to: 'Approver' }]
  @cds.redirection.target
  entity Suppliers as projection on db.Suppliers;

  @readonly @restrict: [
    { grant: 'READ', to: 'OnboardingAgent', where: 'createdBy = $user' },
    { grant: ['READ', 'decide'], to: 'Approver' }
  ]
  entity OnboardingRequests as projection on db.OnboardingRequests actions {
    action decide(decision : String, note : String) returns OnboardingRequests;
  };

  @readonly @restrict: [{ grant: 'READ', to: 'Approver' }]
  entity OnboardingLog as projection on db.OnboardingLog;

  @(requires: 'OnboardingAgent')
  action submitRequest(mailId : String, fromAddress : String, legalName : String, country : String,
                       vatId : String, lei : String, iban : String, contactEmail : String,
                       registryFlags : String, evidence : String, agentRisk : String,
                       agentReasons : String) returns OnboardingRequests;
}
