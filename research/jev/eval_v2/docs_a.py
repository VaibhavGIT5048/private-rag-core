# Synthetic test documents, batch A. Every name, number and address is invented.
# Each entry: (expected subcategory, difficulty, language, text)

DOCS = [
("medical_record", "easy", "en", """Northfield Family Practice — Clinic Visit Note
Patient: Marta Quill (DOB 14/03/1981)  MRN 00-4471  Date of visit: 02 Sep 2026
Chief complaint: persistent dry cough for three weeks, worse at night.
History: non-smoker, seasonal allergies, no fever. Exam: chest clear on auscultation, mild pharyngeal erythema.
Assessment: post-viral cough, likely upper airway cough syndrome.
Plan: trial of nasal steroid spray, review in four weeks or sooner if breathless. Dr. A. Penrose"""),

("lab_result", "easy", "en", """Meridian Diagnostics Laboratory — Test Report
Patient: Owen Thale   Collected: 11 Aug 2026 08:12   Reported: 11 Aug 2026 15:40
Test                     Result    Units     Reference range
Haemoglobin              13.1      g/dL      13.0 – 17.0
White cell count         11.8  H   10^9/L    4.0 – 11.0
Fasting glucose          5.4       mmol/L    3.9 – 5.6
TSH                      2.1       mIU/L     0.4 – 4.0
H = above reference range. Validated by: J. Okafor, Biomedical Scientist"""),

("prescription", "easy", "en", """Rx — Dr. Helena Voss, MD   License 77-2190   Riverside Medical Centre
Patient: Samir Lowe   Age 46   Date: 19/10/2026
Amoxicillin 500 mg capsules — take one capsule three times daily for 7 days. Qty: 21
Ibuprofen 400 mg tablets — one tablet every 8 hours with food as needed for pain. Qty: 20
Refills: 0. Substitution permitted. Signature: H. Voss"""),

("discharge_summary", "easy", "en", """St. Brendan's Hospital — Discharge Summary
Patient: Clara Imber   Admitted: 03/07/2026   Discharged: 08/07/2026   Ward: General Surgery
Reason for admission: acute appendicitis. Procedure: laparoscopic appendicectomy on 03/07/2026, uncomplicated.
Hospital course: recovered well, tolerating diet, wounds clean.
Medications on discharge: paracetamol 1 g four times daily as required.
Follow-up: GP wound check in 10 days; return if fever or increasing pain."""),

("medical_bill", "easy", "en", """Lakeside Medical Group — Patient Statement
Account no. 55120-8   Statement date: 01 Oct 2026   Patient: Jonah Reyes
Date of service   Description                      Charges    Insurance paid   You owe
09/12/2026        Office visit, established        $185.00    $140.00          $45.00
09/12/2026        X-ray, wrist two views           $220.00    $176.00          $44.00
Total patient responsibility: $89.00   Please pay by 31 Oct 2026. Pay online at the patient portal."""),

("insurance_policy", "easy", "en", """Harbourline Insurance — Home Insurance Policy Schedule
Policy number: HL-HOME-883104   Policyholder: Imogen Tate
Period of cover: 01 Nov 2026 to 31 Oct 2027
Buildings cover: €350,000   Contents cover: €60,000   Excess: €250 per claim
Included: fire, storm, flood, theft, accidental damage to glass. Excluded: wear and tear, gradual leaks.
Annual premium: €412.40. Please read the policy wording for full terms and conditions."""),

("insurance_claim", "easy", "en", """Claim Form — Motor Insurance   Claim reference: CLM-2026-04417
Insured: Peter Ashdown   Policy no.: MTR-55023   Vehicle: grey hatchback, reg. KX21 FLM
Date and time of incident: 14 Sep 2026, 17:30   Location: junction of Mill Road and Station Street
Description: third-party vehicle reversed into my stationary car, damaging the front bumper and headlight.
Third party details provided. Photos attached. Estimated repair cost: £1,180.
I declare the information given is true. Signed: P. Ashdown"""),

("insurance_quote", "easy", "en", """Your travel insurance quote — Quote ID TQ-90214 (valid for 30 days)
Traveller: Ana Fierro, age 34   Destination: Japan   Trip dates: 12–26 Dec 2026
Plan options:
 Essential — medical expenses up to $250,000, baggage $1,000 — $48.20
 Comprehensive — medical expenses up to $1,000,000, cancellation $5,000, baggage $2,500 — $86.75
This is a quotation only; cover starts when you complete purchase."""),

("bank_statement", "easy", "en", """Granite Savings Bank — Current Account Statement
Account holder: Lewis Brandt   Account: ****4410   Period: 01 Sep 2026 – 30 Sep 2026
Opening balance: €2,341.17
02 Sep  Card payment SUPERMART          -64.20
05 Sep  Salary ACME LOGISTICS        +3,120.00
10 Sep  Direct debit CITY POWER        -88.50
21 Sep  ATM withdrawal                  -200.00
Closing balance: €5,108.47"""),

("loan_agreement", "easy", "en", """PERSONAL LOAN AGREEMENT
Lender: Northgate Credit Union. Borrower: Felix Amari.
Loan amount: $15,000. Annual interest rate: 7.9% fixed. Term: 48 months.
Monthly repayment: $365.62, due on the 1st of each month starting 1 December 2026.
Late payment fee: $25. The borrower may repay early without penalty.
Default: if two consecutive payments are missed the full balance becomes payable.
Signed by the lender and the borrower on 20 November 2026."""),

("credit_card_statement", "easy", "en", """Aurora Card — Monthly Statement   Card ending 7731
Statement date: 25 Sep 2026   Payment due date: 20 Oct 2026
Previous balance £412.09   Purchases £638.40   Payments -£412.09   Interest £0.00
New balance: £638.40   Minimum payment: £25.00   Credit limit: £4,000
Transactions: 28 Aug STREAMFLIX £10.99 · 03 Sep RAIL TICKETS £86.40 · 14 Sep HOMEWARE STORE £541.01
Purchase rate 24.9% APR."""),

("invoice", "easy", "en", """INVOICE  No. INV-2026-0918
From: Bluepine Design Studio, 12 Harbour Lane, Leeds
Bill to: Copperfield Bakery Ltd, attn. Accounts Payable
Invoice date: 15 Oct 2026   Due date: 14 Nov 2026 (Net 30)
Brand identity package ................ £2,400.00
Website landing page design ............ £1,150.00
Subtotal £3,550.00   VAT 20% £710.00   TOTAL DUE £4,260.00
Bank: Bluepine Design Studio, sort code 00-00-00, account 12345678"""),

("receipt", "easy", "en", """GREENLEAF MARKET   Store #214   Tel 555-0142
19/10/2026  18:42   Till 3   Cashier: Dana
Bananas 1.2kg          1.68
Oat milk 1L            2.10
Sourdough loaf         3.50
Coffee beans 500g      8.95
TOTAL                 16.23
VISA ****8812        16.23   APPROVED
Thank you for shopping with us! Keep this receipt for returns within 30 days."""),

("purchase_order", "easy", "en", """PURCHASE ORDER   PO-44817
Buyer: Westbrook Engineering Ltd, Procurement Dept.   Supplier: Fastline Fixings Co.
Order date: 06 Oct 2026   Required delivery: 20 Oct 2026   Deliver to: Unit 4, Westbrook Industrial Park
Item  Description                   Qty    Unit price   Total
1     M8 stainless hex bolts        2,000  £0.14        £280.00
2     M8 nylon lock nuts            2,000  £0.06        £120.00
Order total: £400.00. Please quote PO number on all invoices. Authorised by: R. Kemp, Buyer"""),

("financial_statement", "easy", "en", """Copperfield Bakery Ltd — Statement of Profit or Loss for the year ended 31 March 2026
                                   2026 (£)      2025 (£)
Revenue                          1,284,300     1,102,750
Cost of sales                     (702,110)     (618,240)
Gross profit                       582,190       484,510
Administrative expenses           (391,400)     (352,880)
Operating profit                   190,790       131,630
Finance costs                      (12,050)      (14,200)
Profit before tax                  178,740       117,430"""),

("tax_return", "easy", "en", """Individual Income Tax Return — Tax year 2025
Taxpayer: Rosa Lindqvist   Taxpayer ID: XXX-XX-4471   Filing status: single
Wages, salaries (from employer statements): 68,420
Interest income: 312   Dividend income: 1,080
Total income: 69,812   Standard deduction: 14,600   Taxable income: 55,212
Total tax: 7,662   Tax withheld: 8,410   Refund due: 748
I declare under penalty of perjury that this return is true and complete."""),

("tax_notice", "easy", "en", """National Revenue Office — Notice of Assessment
To: Daniel Okoro   Reference: NRO/2026/118842   Date of notice: 30 Sep 2026
We have reviewed your return for tax year 2025. We have adjusted your claim for home office expenses.
Amount previously assessed: 0.00   Adjustment: +640.00   Interest: 18.40
Amount payable: 658.40, due by 30 Oct 2026.
If you disagree with this assessment you may lodge an objection within 60 days."""),

("brokerage_statement", "easy", "en", """Summit Brokerage — Quarterly Account Statement   Account: SB-77120 (Individual)
Period: 01 Jul 2026 – 30 Sep 2026
Holdings                Quantity   Price      Market value
Global Index ETF        120        $98.40     $11,808.00
Tech Leaders Fund        45        $210.15     $9,456.75
US Treasury 2031         10        $97.20      $972.00
Activity: bought 20 Global Index ETF on 15 Aug; dividends received $64.20.
Total account value: $22,236.75   Change this quarter: +3.1%"""),

("investment_prospectus", "easy", "en", """Evergreen Sustainable Equity Fund — Key Information Document
Objective: long-term capital growth by investing in companies with strong environmental practices.
Risk indicator: 5 on a scale of 1 (lower risk) to 7 (higher risk).
Ongoing charges: 0.85% per year. Entry charge: none. Recommended holding period: 5 years.
Past performance: 2023 +11.2%, 2024 +6.8%, 2025 -2.4%. Past performance is not a guide to future returns.
Units may be bought or sold on any business day. Read the full prospectus before investing."""),

("nda", "easy", "en", """MUTUAL NON-DISCLOSURE AGREEMENT
This Agreement is made on 2 October 2026 between Orbital Labs Inc. and Kestrel Analytics GmbH (each a "Party").
1. Confidential Information means any non-public technical or business information disclosed by one Party to the other.
2. The receiving Party shall not disclose Confidential Information to any third party and shall use it only to evaluate a possible collaboration.
3. Obligations survive for three (3) years after termination.
4. This Agreement is governed by the laws of England and Wales."""),

("service_agreement", "easy", "en", """MASTER SERVICES AGREEMENT
Between Brightwater Hotels plc ("Client") and CleanSweep Facilities Ltd ("Provider").
1. Services: daily housekeeping and laundry services at the Client's three city hotels as described in Schedule A.
2. Fees: £18,500 per month, invoiced monthly in arrears, payable within 30 days.
3. Service levels: rooms ready by 14:00; service credits apply for failures listed in Schedule B.
4. Term: 24 months from 1 January 2027; either party may terminate on 90 days' written notice."""),

("partnership_agreement", "easy", "en", """GENERAL PARTNERSHIP AGREEMENT — "Fernhill Coffee Roasters"
Partners: Iris Molloy (50%) and Tomás Rivera (50%).
Capital contributions: each partner contributes €20,000 on signing.
Profits and losses shall be shared equally. Each partner devotes full working time to the business.
Decisions above €5,000 require the consent of both partners.
On withdrawal of a partner, the remaining partner may buy the departing share at fair value.
Signed at Galway on 12 August 2026."""),

("terms_of_service", "easy", "en", """Terms of Service — PhotoNest app   Last updated: 1 September 2026
By creating an account or using PhotoNest you agree to these Terms.
1. You must be at least 16 years old to use the service.
2. You keep ownership of photos you upload; you grant us a licence to store and display them to you and people you share with.
3. You must not upload unlawful content. We may suspend accounts that break these Terms.
4. The service is provided "as is". Our liability is limited to the fees you paid in the last 12 months."""),

("court_filing", "easy", "en", """IN THE DISTRICT COURT OF WESTMARCH COUNTY
Harlan Supplies LLC, Plaintiff, v. Corvid Retail Inc., Defendant.   Case No. 2026-CV-04418
COMPLAINT FOR BREACH OF CONTRACT
1. Plaintiff delivered goods valued at $86,400 under a supply agreement dated 3 March 2026.
2. Defendant has failed to pay despite written demand.
WHEREFORE, Plaintiff requests judgment for $86,400 plus interest, costs and attorneys' fees.
Respectfully submitted, M. Calder, Attorney for Plaintiff"""),

("court_judgment", "easy", "en", """HIGH COURT — COMMERCIAL DIVISION   Claim No. HC-2025-001734
Between Lumen Energy Ltd (Claimant) and Parkside Builders Ltd (Defendant)
JUDGMENT   Before the Honourable Justice Ferris   Hand-down date: 9 October 2026
For the reasons given above, I find that the Defendant breached clause 14 of the contract.
IT IS ORDERED that the Defendant pay the Claimant £212,000 in damages within 28 days, together with costs to be assessed."""),
]
