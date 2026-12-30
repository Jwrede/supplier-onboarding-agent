namespace soa;

// Supplier master data of a fictitious buyer (field names loosely after SAP S/4HANA business partner /
// supplier: API_BUSINESS_PARTNER, A_Supplier, A_BusinessPartnerBank).
entity Suppliers {
  key ID      : String(10);
      name    : String(120);
      country : String(2);
      vatId   : String(20);
      iban    : String(34);
      status  : String(10); // active | blocked
}

// One supplier registration, prepared by the onboarding agent from a mail and decided by people.
entity OnboardingRequests {
  key ID            : UUID;
      mailId        : String(40);
      fromAddress   : String(200);
      legalName     : String(120);
      country       : String(2);
      vatId         : String(20);
      lei           : String(20);
      iban          : String(34);
      contactEmail  : String(200);
      flags         : String(500);  // comma separated, registry checks (agent side) and ERP checks
      evidence      : LargeString;  // JSON: VIES, GLEIF, sanctions hits, ERP matches
      gate          : String(10);   // clean | review | reject, computed by the ERP
      agentRisk     : String(10);   // low | medium | high, the LLM's own judgement (informational)
      agentReasons  : LargeString;
      status        : String(20);   // submitted | first_approval | approved | rejected
      firstApprover : String(60);
      firstNote     : String(500);
      decidedBy     : String(60);
      decidedAt     : Timestamp;
      decisionNote  : String(500);
      supplier      : Association to Suppliers;
      createdBy     : String(60);
      createdAt     : Timestamp;
}

entity OnboardingLog {
  key ID        : UUID;
      request   : Association to OnboardingRequests;
      at        : Timestamp;
      user      : String(60);
      event     : String(40);
      detail    : String(500);
}
