# Synthetic test documents, batch B. Every name, number and address is invented.

DOCS = [
("legal_notice", "easy", "en", """CEASE AND DESIST — WITHOUT PREJUDICE SAVE AS TO COSTS
To: Nimbus Prints Ltd   From: Arden & Coyle Solicitors, on behalf of Hollow Oak Studio
Date: 4 October 2026
Our client owns the copyright in the "Hollow Oak" illustration series. You are selling prints of these works without permission.
We demand that you (1) stop all sales within 7 days, (2) remove the listings, and (3) account for all profits.
If you fail to comply, our client will commence proceedings without further notice."""),

("patent", "easy", "en", """UNITED STATES PATENT APPLICATION — Publication No. US 2026/0144821 A1
Title: Self-cleaning filter assembly for portable water bottles
Inventors: Rhea Sandoval; Kai Nakamura
Abstract: A filter assembly comprising a ceramic membrane and a rotating scraper actuated by the bottle cap...
Claims:
1. A filter assembly comprising: a housing; a ceramic membrane disposed within the housing; and a scraper rotatably coupled to the cap such that rotation of the cap removes deposits from the membrane.
2. The assembly of claim 1, wherein the membrane has a pore size below 0.2 micrometres."""),

("trademark_filing", "easy", "en", """Application for Registration of a Trade Mark — Form TM-1
Applicant: Fernhill Coffee Roasters, Galway   Mark: FERNHILL (word mark) with leaf logo
Classes: 30 (coffee, coffee beans, ground coffee); 43 (café services)
Basis of application: use in commerce since March 2025
Description of mark: the word FERNHILL in lowercase serif letters beside a stylised fern leaf.
Fee paid: €170 for first class, €50 for each additional class."""),

("lease_agreement", "easy", "en", """RESIDENTIAL TENANCY AGREEMENT
Landlord: Gerald Finch. Tenant: Priya Nair. Property: Flat 3, 18 Elm Grove, Bristol.
Term: 12 months from 1 November 2026. Rent: £1,250 per calendar month payable in advance on the 1st.
Deposit: £1,440, protected in a government-approved scheme.
The tenant shall keep the property clean, not sublet without consent, and allow access for repairs with 24 hours' notice.
The landlord is responsible for structural repairs and the boiler."""),

("property_deed", "easy", "en", """DEED OF SALE
THIS DEED is made on 15 August 2026 BETWEEN Harold Pierce (the "Seller") AND Mei Lin Zhao (the "Buyer").
The Seller hereby transfers to the Buyer, with full title guarantee, the freehold property known as 22 Orchard Close, Ashby, registered under title number AB 448210.
Consideration: the Buyer has paid the Seller the sum of £395,000, receipt of which the Seller acknowledges.
Signed as a deed by the Seller in the presence of a witness."""),

("property_listing", "easy", "en", """FOR SALE — Charming 3-bedroom townhouse, 41 Weaver Street
Asking price: €465,000
• 3 bedrooms, 2 bathrooms, 118 m² • South-facing garden • Renovated kitchen (2024)
• Energy rating B • 5 minutes' walk to the tram and primary school
Viewings by appointment — contact Lindenhof Estate Agents, tel. 555-0190.
Offers in excess of the asking price will be considered."""),

("employment_contract", "easy", "en", """CONTRACT OF EMPLOYMENT
Employer: Westbrook Engineering Ltd. Employee: Aisha Bello.
Job title: Mechanical Design Engineer. Start date: 4 January 2027. Place of work: Westbrook Industrial Park.
Salary: £48,000 per year, paid monthly. Hours: 37.5 per week, Monday to Friday.
Holiday: 25 days plus public holidays. Probation: 6 months. Notice period after probation: 1 month by either party.
Pension: auto-enrolment, employer contribution 5%."""),

("payslip", "easy", "en", """PAYSLIP — Westbrook Engineering Ltd   Pay period: October 2026   Pay date: 28/10/2026
Employee: Aisha Bello   Employee no. 10442   Tax code 1257L
Basic salary            4,000.00
Overtime (6 h)            184.62
Gross pay               4,184.62
Income tax               -585.40
National insurance       -239.11
Pension (5%)             -209.23
Net pay                 3,150.88"""),

("job_offer_letter", "easy", "en", """Dear Mr. Haddad,
We are delighted to offer you the position of Senior Data Analyst at Kestrel Analytics GmbH, reporting to the Head of Insights.
Your starting salary will be €72,000 per year, with a start date of 1 February 2027, subject to satisfactory references.
Please confirm your acceptance by signing and returning this letter by 15 November 2026.
We look forward to welcoming you to the team.
Kind regards, Lena Hoffmann, People Team"""),

("performance_review", "easy", "en", """Annual Performance Review — 2026
Employee: Tom Whitaker   Role: Customer Support Lead   Reviewer: S. Mendez
Goals: (1) reduce average response time below 4 hours — achieved (3.2 h); (2) launch help-centre articles — partly achieved.
Strengths: calm under pressure, coaches new starters well.
Development areas: delegate more; improve reporting to management.
Overall rating: 4 of 5 — Exceeds expectations. Next steps: leadership course in Q1 2027."""),

("resume_cv", "easy", "en", """JORDAN PIKE
Product Designer · Manchester · jordan.pike@example.com
EXPERIENCE
2022–present  Senior Product Designer, Loomly — led redesign of onboarding, +18% activation
2019–2022     UX Designer, Brightpath Software — designed mobile banking flows
EDUCATION
BA Graphic Design, Northern Arts University, 2019
SKILLS
Figma, prototyping, user research, design systems, HTML/CSS"""),

("job_description", "easy", "en", """We're hiring: Warehouse Team Leader (full-time) — Fastline Fixings Co., Coventry
About the role: lead a team of 12 operatives across picking, packing and dispatch.
Responsibilities: plan shifts, monitor productivity, enforce health and safety, train new starters.
Requirements: 2+ years' warehouse experience, forklift licence desirable, strong communication.
Salary: £31,000–£34,000 plus shift allowance. Apply with your CV by 30 November 2026."""),

("syllabus", "easy", "en", """ECON 210 — Intermediate Microeconomics — Spring 2027
Instructor: Dr. Paula Greer   Lectures: Tue/Thu 10:00–11:30, Room B204   Office hours: Wed 14:00–16:00
Textbook: Varian, Intermediate Microeconomics (9th ed.)
Week 1 Consumer preferences · Week 2 Utility · Week 3 Budget constraints · Week 4 Demand ...
Grading: problem sets 20%, midterm 30%, final exam 40%, participation 10%.
Late work loses 10% per day. Academic integrity policy applies."""),

("transcript", "easy", "en", """OFFICIAL ACADEMIC TRANSCRIPT — Riverbend University
Student: Nadia Farouk   Student ID: 2021-08841   Programme: BSc Computer Science
Term       Course                                Credits   Grade
Fall 2023  CS101 Introduction to Programming     4         A
Fall 2023  MATH140 Calculus I                    4         B+
Spring 24  CS201 Data Structures                 4         A-
Cumulative GPA: 3.71   Degree awarded: —   This transcript is not valid without the registrar's seal."""),

("lecture_notes", "easy", "en", """Lecture 7 — Photosynthesis: the light-dependent reactions
1. Location: thylakoid membranes of the chloroplast.
2. Photosystem II absorbs light (680 nm); water is split, releasing O2, protons and electrons.
3. Electrons pass along the electron transport chain to photosystem I, pumping protons into the thylakoid space.
4. ATP synthase uses the proton gradient to make ATP; NADP+ is reduced to NADPH.
Key takeaway: light energy is converted into chemical energy (ATP and NADPH) used in the Calvin cycle.
Next lecture: the Calvin cycle."""),

("admission_letter", "easy", "en", """Office of Admissions — Riverbend University
Dear Leo Martins,
Congratulations! On behalf of the Admissions Committee, I am pleased to offer you admission to the Bachelor of Engineering programme for the Fall 2027 intake.
Your offer is conditional on achieving the grades stated in your application.
To accept, log in to the applicant portal and pay the enrolment deposit of $500 by 1 May 2027.
Sincerely, Dr. Gwen Harlow, Director of Admissions"""),

("certificate_diploma", "easy", "en", """CERTIFICATE OF COMPLETION
This is to certify that
SOFIA REINHOLT
has successfully completed the course
Advanced Project Management (40 hours)
and has demonstrated the required competencies.
Awarded on 22 September 2026 by Northbridge Professional Academy.
Certificate no. NPA-2026-11873   Signed: Director of Studies"""),

("research_paper", "easy", "en", """Effects of Intermittent Fasting on Sleep Quality in Adults: A Randomised Controlled Trial
Abstract — Background: The effect of time-restricted eating on sleep is unclear. Methods: 120 adults were randomised to 16:8 time-restricted eating or usual diet for 12 weeks; sleep was measured by actigraphy. Results: sleep efficiency did not differ between groups (mean difference 0.8%, 95% CI −1.2 to 2.8). Conclusions: time-restricted eating did not affect objectively measured sleep.
Keywords: intermittent fasting, sleep, randomised trial
1. Introduction ... 2. Methods ... References: [1] ... [2] ..."""),

("grant_proposal", "easy", "en", """Research Grant Application — Coastal Ecology Programme
Project title: Mapping seagrass recovery after storm damage using drones
Principal investigator: Dr. Ewan MacRae, Department of Marine Science
Requested amount: £248,000 over 36 months
Aims: (1) build a drone-based method to map seagrass cover; (2) measure recovery rates at 12 sites.
Budget summary: staff £162,000; equipment £38,000; fieldwork £31,000; dissemination £17,000.
Expected impact: guidance for coastal managers on restoration priorities."""),

("lab_protocol", "easy", "en", """Protocol: Bacterial genomic DNA extraction (spin column)
Materials: overnight culture (2 mL), lysis buffer, proteinase K, ethanol 96–100%, spin columns, elution buffer.
1. Pellet cells by centrifuging 2 mL culture at 5,000 × g for 10 min. Discard supernatant.
2. Resuspend pellet in 180 µL lysis buffer; add 20 µL proteinase K. Incubate at 56 °C for 30 min.
3. Add 200 µL ethanol, mix, and load onto the spin column. Centrifuge 1 min at 6,000 × g.
4. Wash twice with wash buffer. Elute DNA in 100 µL elution buffer. Store at −20 °C.
Safety: wear gloves and eye protection."""),

("government_form", "easy", "en", """APPLICATION FOR A RESIDENTS' PARKING PERMIT — Form RP2   City of Westmarch, Parking Services
Section 1 — Applicant details: Full name ______  Address ______  Postcode ______
Section 2 — Vehicle details: Registration number ______  Make/model ______
Section 3 — Proof of residence: attach a council tax bill or tenancy agreement dated within the last 3 months.
Section 4 — Declaration: I confirm the information given is correct. Signature ______ Date ______
Fee: £60 per year. Return this form to Parking Services, Civic Centre."""),

("public_notice", "easy", "en", """PUBLIC NOTICE — TEMPORARY ROAD CLOSURE
The City of Westmarch gives notice that Harbour Road, between Quay Street and Mill Lane, will be closed to all vehicles from 07:00 on 9 November 2026 to 19:00 on 13 November 2026 to allow resurfacing works.
Diversion: via Station Street and Canal Way. Pedestrian access to properties will be maintained.
Enquiries: Highways Department, tel. 555-0100.
Dated 20 October 2026. Director of Highways."""),

("permit_license", "easy", "en", """PREMISES LICENCE — Licensing Act
Licence number: WM/PL/2026/0731   Premises: The Copper Kettle, 5 Market Square, Westmarch
Licence holder: Copper Kettle Hospitality Ltd
Licensable activities authorised: sale of alcohol for consumption on the premises; recorded music.
Permitted hours: Monday–Saturday 11:00–23:00; Sunday 12:00–22:30.
Conditions: CCTV to be maintained; Challenge 25 policy. Issued by the Licensing Authority on 1 July 2026."""),

("identity_document", "easy", "en", """REPUBLIC OF VALDORIA — NATIONAL IDENTITY CARD
Surname: ARANDA   Given names: LUCIA MARIA
Sex: F   Nationality: VALDORIAN   Date of birth: 07 06 1990
Document no.: VD8841207   Date of expiry: 06 06 2031
Place of birth: PORTO VELLA
IDVLDVD88412071<<<<<<<<<<<<<<<
9006077F3106065VLD<<<<<<<<<<<4
ARANDA<<LUCIA<MARIA<<<<<<<<<<<"""),

("civil_certificate", "easy", "en", """CERTIFIED COPY OF AN ENTRY OF BIRTH
Registration district: Ashby   Entry no. 412
Date and place of birth: Fourteenth March 2026, Ashby General Hospital
Name: Oliver James Hartley   Sex: Male
Father: Simon Hartley, teacher   Mother: Emma Hartley (née Doyle), nurse
Informant: Emma Hartley, mother   Registered on 2 April 2026 by the Registrar.
CAUTION: there are offences relating to falsifying or altering a certificate."""),
]
