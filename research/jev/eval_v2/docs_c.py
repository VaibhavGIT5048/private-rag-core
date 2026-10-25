# Synthetic test documents, batch C. Every name, number and address is invented.

DOCS = [
("visa_document", "easy", "en", """DECISION ON YOUR VISA APPLICATION
Applicant: Ravi Menon   Application ref.: VAL-2026-77104   Nationality: Indian
Visa type: Skilled Worker visa   Sponsor: Kestrel Analytics GmbH
Decision: GRANTED. Valid from 01 Jan 2027 to 31 Dec 2029. Conditions: work only for the named sponsor; no recourse to public funds.
Collect your residence permit card within 10 days of arrival. Immigration and Border Directorate"""),

("board_minutes", "easy", "en", """MINUTES OF A MEETING OF THE BOARD OF DIRECTORS — Orbital Labs Inc.
Held on 18 September 2026 at 10:00, Head Office. Present: J. Carver (Chair), M. Ito, S. Banerjee, R. Dale. In attendance: Company Secretary.
1. Quorum: a quorum was present.
2. Q2 financial results: the CFO presented results; the Board approved the interim accounts.
3. Dividend: RESOLVED that an interim dividend of $0.04 per share be paid on 30 October 2026.
4. Appointment: RESOLVED that L. Moreau be appointed as non-executive director.
There being no further business the meeting closed at 11:45."""),

("annual_report", "easy", "en", """Lumen Energy Ltd — Annual Report and Accounts 2025/26
Chair's statement: This year we connected 42,000 new customers and grew revenue by 18%.
Strategic report: our three priorities are grid-scale storage, customer service and cost discipline.
Key performance indicators: revenue £412m (+18%); operating margin 9.4%; customer satisfaction 82%.
Principal risks: wholesale price volatility, regulation, cyber security.
Directors' remuneration report, corporate governance statement and audited financial statements follow."""),

("articles_of_incorporation", "easy", "en", """ARTICLES OF ASSOCIATION of PARKSIDE ROBOTICS LIMITED (a private company limited by shares)
1. Interpretation: in these articles "director" means a director of the company.
2. Liability of members: the liability of the members is limited to the amount, if any, unpaid on the shares held by them.
3. Directors' general authority: subject to the articles, the directors are responsible for the management of the company's business.
4. Share capital: the company may issue shares of different classes by ordinary resolution.
5. Name: the name of the company is Parkside Robotics Limited."""),

("business_plan", "easy", "en", """Business Plan — Fernhill Coffee Roasters (2027–2029)
Executive summary: a specialty roastery supplying cafés and online subscribers in the west of Ireland.
Market: 340 independent cafés in the region; online coffee subscriptions growing 15% per year.
Strategy: wholesale contracts with 40 cafés by end of 2027; direct-to-consumer subscription launch in Q2 2027.
Financial projections: revenue €310k (2027), €520k (2028), €780k (2029); break-even in month 20.
Funding required: €120,000 for a second roaster and packaging line."""),

("market_research_report", "easy", "en", """Plant-Based Milk in Northern Europe — Market Research Report, Q3 2026
Methodology: online survey of 2,400 consumers in five countries; retail scan data from 1,100 stores.
Key findings: 38% of respondents buy plant-based milk at least weekly (up from 31% in 2024). Oat leads with 54% share, followed by almond (19%) and soy (14%).
Price sensitivity is high: 46% would switch brand for a 10% discount.
Competitive landscape: three brands hold 71% of the market.
Outlook: market expected to grow 7–9% annually to 2030."""),

("marketing_brochure", "easy", "en", """DISCOVER BRIGHTWATER SPA RETREATS
Escape the everyday — relax in our thermal pools, enjoy signature treatments and award-winning dining.
✔ 2-night Spa Break from just £289 per person
✔ Includes breakfast, a 50-minute massage and full use of the spa
✔ Free cancellation up to 7 days before arrival
Book now at brightwater-example.com or call 555-0177 and quote AUTUMN26 for a complimentary glass of prosecco!"""),

("press_release", "easy", "en", """FOR IMMEDIATE RELEASE
Orbital Labs raises $40 million Series B to scale satellite imaging platform
SAN FRANCISCO, 21 October 2026 — Orbital Labs Inc., a provider of satellite imagery analytics, today announced a $40 million Series B funding round led by Northstar Ventures.
"This investment lets us bring daily monitoring to farmers and insurers worldwide," said CEO Jun Carver.
About Orbital Labs: founded in 2021, the company employs 120 people.
Media contact: press@orbital-example.com"""),

("sales_proposal", "easy", "en", """Proposal for Copperfield Bakery Ltd — Point-of-Sale System Upgrade
Prepared by: Tillwise Retail Systems   Date: 8 October 2026   Valid until: 8 November 2026
Your challenge: slow checkout at peak times and no stock visibility across your four shops.
Our solution: 8 tablet tills with integrated card readers and cloud stock management.
Investment: hardware £6,400 one-off; software £180 per month; installation and training included.
Why Tillwise: 1,200 retailers served; 24/7 support. Next step: sign the attached order form."""),

("technical_documentation", "easy", "en", """Payments Service — Architecture Overview (v2.3)
1. Purpose: the payments service authorises and captures card payments for the web shop.
2. Components: API gateway → payments-api (Go) → PostgreSQL (ledger) and Redis (idempotency keys); outbound calls to the card processor via a retrying queue worker.
3. Deployment: Kubernetes, 3 replicas per region; blue/green releases.
4. Configuration: PROCESSOR_URL, LEDGER_DSN, IDEMPOTENCY_TTL (default 24h).
5. Failure handling: processor timeouts are retried up to 5 times with exponential backoff; duplicate requests return the original result."""),

("api_reference", "easy", "en", """GET /v1/orders/{order_id}
Returns a single order.
Path parameters: order_id (string, required) — the order's ID.
Query parameters: expand (string, optional) — comma-separated list: items, customer.
Response 200 (application/json):
{ "id": "ord_123", "status": "paid", "total": 4260, "currency": "GBP", "items": [...] }
Errors: 401 unauthorized — missing or invalid API key; 404 not_found — no order with this ID.
Rate limit: 100 requests per minute per key."""),

("release_notes", "easy", "en", """PhotoNest 4.2.0 — Release notes (17 October 2026)
New
• Shared albums now support up to 50 contributors.
• Dark mode on Android follows the system setting.
Improved
• Uploads resume automatically after a dropped connection.
Fixed
• Crash when rotating a video on iPad (#2231).
• Timestamps shown in the wrong time zone after travel (#2198).
Known issues: live photos may not play in shared albums on the web."""),

("incident_report", "easy", "en", """Post-Incident Report — INC-2026-091: Payment failures
Date: 12 October 2026, 14:05–15:20 UTC (75 minutes)   Severity: SEV-2
Impact: 31% of checkout attempts failed; approx. 2,900 customers affected.
Root cause: an expired TLS certificate on the connection to the card processor.
Detection: alert on checkout error rate at 14:09.
Resolution: certificate renewed and services restarted at 15:18.
Action items: automate certificate renewal (owner: Platform team, due 31 Oct); add expiry monitoring 30 days ahead."""),

("privacy_policy", "easy", "en", """Privacy Policy — Greenleaf Market loyalty programme
Who we are: Greenleaf Market Ltd is the controller of your personal data.
What we collect: your name, email, postcode and the items you buy with your loyalty card.
Why: to give you points and personalised offers (legal basis: contract and legitimate interests).
Sharing: we use service providers for email delivery and hosting; we never sell your data.
Retention: we keep your data while your account is active and for 2 years after.
Your rights: access, correction, deletion, objection. Contact our Data Protection Officer at privacy@greenleaf-example.com."""),

("compliance_audit", "easy", "en", """Internal Audit Report — ISO 27001 Readiness Assessment
Organisation: Kestrel Analytics GmbH   Audit period: 1–12 September 2026   Lead auditor: B. Novak
Scope: information security controls for the analytics platform.
Findings: 2 major non-conformities (no formal access review; incomplete supplier risk assessments); 5 minor non-conformities; 3 observations.
Overall opinion: partially compliant. Certification audit not recommended until major findings are closed.
Corrective action plan required within 30 days."""),

("flight_booking", "easy", "en", """BOOKING CONFIRMATION — E-TICKET
Booking reference: Q7XK2M   Passenger: MS ANA FIERRO
Flight AZ 714   Frankfurt (FRA) → Tokyo Haneda (HND)   12 Dec 2026  dep 13:45  arr 09:20 (+1)
Flight AZ 715   Tokyo Haneda (HND) → Frankfurt (FRA)   26 Dec 2026  dep 11:10  arr 17:05
Class: Economy (V)   Baggage: 1 × 23 kg   Seat: 34A / 33A
Ticket number: 220-4412789301. Check-in opens 24 hours before departure."""),

("travel_itinerary", "easy", "en", """Lisbon & Porto — 6-day itinerary
Day 1 Lisbon: arrive, check in, sunset walk in Alfama, dinner with fado.
Day 2 Lisbon: tram 28, São Jorge Castle, afternoon in Belém (tower, pastries).
Day 3 Day trip to Sintra: Pena Palace and Quinta da Regaleira.
Day 4 Train to Porto (2h 45m); Ribeira riverside; port wine cellar tour.
Day 5 Porto: Livraria Lello, Clérigos Tower, Douro river cruise.
Day 6 Fly home from Porto (OPO) at 16:30."""),

("hotel_reservation", "easy", "en", """Reservation confirmed — Hotel Lindenhof
Confirmation number: 58831204   Guest: Mr. Felix Amari
Check-in: Fri 14 Nov 2026 (from 15:00)   Check-out: Sun 16 Nov 2026 (until 11:00)   2 nights
Room: Superior Double, city view, breakfast included   Guests: 2 adults
Total price: €356.00 incl. taxes; city tax €6.00 per night payable at the hotel.
Free cancellation until 12 Nov 2026, 18:00."""),

("utility_bill", "easy", "en", """CITY POWER & WATER — Your bill   Account no. 4471-0098-22
Billing period: 01 Aug 2026 – 31 Aug 2026   Bill date: 05 Sep 2026   Due date: 25 Sep 2026
Electricity: meter readings 18,204 → 18,512 = 308 kWh × €0.268 = €82.54
Water: 9.4 m³ × €2.10 = €19.74
Standing charges: €11.20   VAT: €8.98
Amount due: €122.46 — will be collected by direct debit on 25 Sep 2026."""),

("phone_internet_bill", "easy", "en", """Skylink Mobile & Broadband — Monthly bill   Account: SKY-9910422
Bill date: 03 Oct 2026   Period: 03 Sep – 02 Oct 2026
Fibre broadband 500 Mb ............ £32.00
Mobile plan 30GB (07700 900123) ... £14.00
Roaming (EU, 3 days) .............. £0.00
Calls to premium numbers .......... £3.60
Total: £49.60 — to be paid by direct debit on 17 Oct 2026."""),

("order_confirmation", "easy", "en", """Thanks for your order, Jordan!
Order #A-2026-558104 placed on 19 October 2026
1 × Wireless noise-cancelling headphones (black) — £129.00
2 × USB-C charging cable 2 m — £17.98
Delivery: Standard (3–5 working days) — free   Order total: £146.98
Shipping to: J. Pike, 7 Canal Street, Manchester
We'll email you when your order has been dispatched. Track it in your account."""),

("return_refund", "easy", "en", """Your refund has been processed
Return reference: RMA-77120   Original order: #A-2026-558104
Item returned: 1 × Wireless noise-cancelling headphones (black) — reason: faulty left ear cup.
We received your return on 28 October 2026 and inspected it.
Refund amount: £129.00 to your Visa card ending 8812. Please allow 3–5 working days for it to appear.
Return shipping was free."""),

("shipping_waybill", "easy", "en", """PARCELFAST — Shipping label / waybill
Tracking no.: PF 4412 7781 09GB   Service: Next Day   Weight: 2.4 kg   Pieces: 1/1
FROM: Bluepine Design Studio, 12 Harbour Lane, Leeds LS1
TO: Copperfield Bakery Ltd, 3 Bread Street, York YO1
Ship date: 20 Oct 2026   Reference: INV-2026-0918
Signature required on delivery. ||||| ||| |||| || ||||| (barcode)"""),

("bill_of_lading", "easy", "en", """BILL OF LADING — B/L No. NSLU-2026-118804 (original)
Shipper: Westbrook Engineering Ltd, Coventry, UK
Consignee: To order of Banco Austral, Santos, Brazil   Notify party: Austral Maquinas Ltda.
Vessel: MV Northern Star  Voyage 226W   Port of loading: Felixstowe   Port of discharge: Santos
Container no.: NSLU 448210-7 (40' HC)   Seal: 0098812
Description of goods: 6 crates industrial pump assemblies, gross weight 11,420 kg
Freight: prepaid. Shipped on board 15 October 2026."""),

("product_specification", "easy", "en", """Product Specification — Model HX-40 Hydraulic Pump Assembly
Rated flow: 40 L/min at 1,500 rpm   Maximum pressure: 250 bar   Displacement: 28 cm³/rev
Housing material: cast iron EN-GJL-250   Shaft: hardened steel, keyed Ø 22 mm
Mounting: SAE A 2-bolt flange   Ports: inlet G1", outlet G3/4"
Operating temperature: −20 °C to +80 °C   Fluid: mineral hydraulic oil ISO VG 32–68
Weight: 14.2 kg. Drawing reference: HX-40-ASM-003 rev C."""),
]
