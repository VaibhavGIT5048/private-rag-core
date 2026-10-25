# Synthetic hard cases. Every name, number and address is invented.
# difficulty: near (look-alike subcategory), lang (non-English), ocr (scan noise), short, mixed

DOCS = [
# --- look-alikes -------------------------------------------------------------
("receipt", "near", "en", """PAYMENT RECEIVED — Bluepine Design Studio
Receipt no. R-2026-0441   Date: 13 Nov 2026
Received from Copperfield Bakery Ltd the sum of £4,260.00 in full settlement of invoice INV-2026-0918.
Payment method: bank transfer. Balance outstanding: £0.00
Thank you for your business."""),

("sales_proposal", "near", "en", """QUOTATION Q-2026-311   Valid for 30 days
To: Copperfield Bakery Ltd   From: Bluepine Design Studio
Packaging redesign for 6 product lines ........ £3,900.00
Print-ready artwork and colour proofs .......... £650.00
Estimated total: £4,550.00 + VAT
This is not a request for payment. To proceed, reply to accept and we'll schedule a kick-off meeting."""),

("medical_bill", "near", "en", """INVOICE — Dr. K. Brandt, Private Dermatology Practice   Invoice no. 2026-1187
Patient: Mrs. Sofia Reinholt   Date of treatment: 07.10.2026
Consultation, skin examination ............ €95.00
Removal of skin lesion incl. histology ..... €240.00
Total: €335.00, payable within 14 days. This invoice can be submitted to your health insurer for reimbursement."""),

("insurance_quote", "near", "en", """Home insurance renewal — your price for next year
Policy HL-HOME-883104 renews on 01 Nov 2027. If you do nothing, we will renew at the price below.
Buildings €350,000 · Contents €60,000 · Excess €250
Renewal premium: €438.10 (last year €412.40).
Want to change your cover or compare options? Call us before 25 Oct 2027. We have not yet taken any payment."""),

("meeting_minutes", "near", "en", """Marketing team stand-up — notes
Thu 22 Oct, 09:30 (15 min)   Present: Ana, Felix, Priya, Jordan
• Ana: autumn campaign emails go out Monday; open rate last week 31%.
• Felix: waiting on legal sign-off for the giveaway terms.
• Priya: social calendar for November drafted — please comment by Friday.
Decisions: postpone the podcast ad until December.
Actions: Felix to chase legal (today); Jordan to resize banners for mobile."""),

("project_plan", "near", "en", """Office move — plan
Goal: move 85 staff from Quay House to the new Canal Street office over the weekend of 13–14 March 2027 with no lost working days.
Workstreams & owners: fit-out (R. Kemp), IT & network (A. Bello), furniture & removals (T. Whitaker), communications (S. Mendez).
Timeline: lease signed Nov · fit-out Dec–Feb · IT install 1–5 Mar · move weekend 13–14 Mar · snagging until 31 Mar.
Budget £210,000. Key risk: fit-out contractor availability in January."""),

("status_report", "near", "en", """Office move — update for the leadership team (week 9)
Status: GREEN. Fit-out is 60% complete and on schedule; network cabling started this week.
Spend to date: £118,400 of £210,000.
Issue resolved: furniture supplier delay — replacement desks confirmed for 2 March.
Coming up: IT install 1–5 March; staff packing guide goes out next Monday."""),

("job_offer_letter", "near", "en", """Subject: Offer — Warehouse Team Leader
Hi Marcus,
Great news — we'd like you to join Fastline Fixings as Warehouse Team Leader starting 11 January.
Salary £33,000 plus shift allowance. Your full contract of employment will follow from HR once you accept.
Could you let me know by Friday whether you'd like to accept?
Cheers, Dana (Operations Manager)"""),

("police_report", "near", "en", """Witness statement — Westmarch Police   Ref. WP/26/120017
I, Grace Holloway, make this statement voluntarily. On 20 October 2026 at about 18:15 I was standing at the bus stop on Station Street when I saw a blue van go through the red light and hit a cyclist.
The van did not stop and drove off towards Canal Way. I remember part of the registration: KM24.
The cyclist was conscious; I called an ambulance. Signed: G. Holloway"""),

("incident_report", "near", "en", """Incident summary — Email outage, 3 Oct 2026
What happened: outbound email from the help desk stopped for 2 h 10 min (11:40–13:50) after a DNS record was deleted during a domain cleanup.
Who was affected: ~640 customer replies were queued, then delivered once fixed. No data was lost.
Why: the cleanup script had no allow-list for records in use.
Follow-ups: add allow-list; require peer review for DNS changes; alert on queue length."""),

("grant_proposal", "near", "en", """Project summary (for the funding panel)
We seek €180,000 over two years to test whether school-based breakfast clubs improve maths attainment among 9–11 year olds.
Design: 40 schools randomised to start the club now or in two years; outcome is the standardised maths score at the end of year 1.
Team: Dr. M. Ito (education economics), Dr. P. Greer (statistics).
Value for money: results will inform national policy on free school breakfasts."""),

("tax_return", "near", "en", """VAT Return — Copperfield Bakery Ltd   VAT reg. GB 000 0000 00   Period: 07/26 – 09/26
Box 1 VAT due on sales: £21,412.60
Box 4 VAT reclaimed on purchases: £8,903.15
Box 5 Net VAT to pay: £12,509.45
Box 6 Total sales excl. VAT: £107,063
Box 7 Total purchases excl. VAT: £44,515
Submitted electronically on 30 Oct 2026. Declaration: the information is true and complete."""),

("prescription", "near", "en", """Repeat prescription request — approved
Patient: Owen Thale   Requested via patient app on 18 Oct 2026
Approved by: Dr. A. Penrose   Sent electronically to: Market Square Pharmacy
• Levothyroxine 50 micrograms tablets — one each morning — 28 tablets
• Atorvastatin 20 mg tablets — one at night — 28 tablets
Ready for collection from 20 Oct. Next medication review due: March 2027."""),

("board_minutes", "near", "en", """Parkside Robotics Limited — Written resolution of the directors
Date: 14 October 2026
The directors, being all the directors entitled to vote, resolve as follows:
1. THAT the company opens a business account with Granite Savings Bank, and that any two directors may sign on the account.
2. THAT 2,000 ordinary shares of £0.01 each be allotted to Northstar Ventures at £25.00 per share.
Signed: H. Okafor (director), L. Moreau (director)"""),

# --- non-English ---------------------------------------------------------------
("invoice", "lang", "de", """RECHNUNG Nr. 2026-0732
Lindenhof Druckerei GmbH · Bahnhofstraße 14 · 60311 Frankfurt am Main
An: Kestrel Analytics GmbH, Buchhaltung   Rechnungsdatum: 12.10.2026   Fällig: 26.10.2026
Pos. 1  Visitenkarten, 500 Stück ........ 89,00 €
Pos. 2  Flyer A5, 2.000 Stück .......... 214,00 €
Nettobetrag 303,00 €   zzgl. 19 % USt. 57,57 €   Gesamtbetrag 360,57 €
Bitte überweisen Sie den Betrag unter Angabe der Rechnungsnummer."""),

("medical_record", "lang", "de", """Arztbrief — Praxis Dr. med. Jonas Keller, Innere Medizin
Patientin: Frau Lucia Aranda, geb. 07.06.1990   Untersuchung am 15.10.2026
Anamnese: seit zwei Wochen Oberbauchschmerzen nach dem Essen, kein Gewichtsverlust.
Befund: Abdomen weich, Druckschmerz im Epigastrium. Sonographie unauffällig.
Diagnose: Verdacht auf Gastritis.
Therapie: Pantoprazol 40 mg 1× täglich für 4 Wochen; Wiedervorstellung bei Beschwerdepersistenz."""),

("lease_agreement", "lang", "fr", """CONTRAT DE LOCATION — LOCAL À USAGE D'HABITATION
Bailleur : M. Henri Dubois. Locataire : Mme Claire Martin.
Logement : appartement de 3 pièces, 64 m², 12 rue des Lilas, 69003 Lyon.
Durée : 3 ans à compter du 1er décembre 2026. Loyer mensuel : 980 € hors charges ; charges : 90 €.
Dépôt de garantie : 980 €. Le locataire s'engage à user paisiblement des locaux et à souscrire une assurance habitation."""),

("employment_contract", "lang", "fr", """CONTRAT DE TRAVAIL À DURÉE INDÉTERMINÉE
Entre la société Orbital Labs France SAS et M. Karim Haddad.
Poste : ingénieur logiciel. Date d'entrée : 4 janvier 2027. Lieu de travail : Paris.
Rémunération brute annuelle : 58 000 €, versée en douze mensualités.
Durée du travail : 35 heures par semaine. Période d'essai : 4 mois. Congés payés : 25 jours ouvrés."""),

("lab_result", "lang", "es", """Laboratorio Clínico Santa Elena — Informe de resultados
Paciente: Javier Moreno   Fecha de extracción: 09/10/2026
Prueba                 Resultado   Unidades   Valores de referencia
Colesterol total       238 *       mg/dL      < 200
Colesterol LDL         161 *       mg/dL      < 130
Triglicéridos          142         mg/dL      < 150
Glucosa en ayunas      94          mg/dL      70 – 100
* Valor fuera del rango de referencia."""),

("bank_statement", "lang", "es", """Banco Austral — Extracto de cuenta corriente
Titular: Lucía Aranda   Cuenta: ES00 0000 0000 00 0000004410   Periodo: 01/09/2026 – 30/09/2026
Saldo inicial: 1.842,30 €
03/09  Recibo luz ELECTRA SUR         -61,20
05/09  Nómina ORBITAL LABS          +2.640,00
12/09  Compra tarjeta MERCADONA        -84,75
Saldo final: 4.336,35 €"""),

("payslip", "lang", "hi-latn", """VETAN PARCHI (Salary Slip) — Sharma Textiles Pvt. Ltd.
Mahina: September 2026   Karmachari: Rohit Verma   Karmachari sankhya: ST-0441   Vibhag: Utpadan
Mool vetan (Basic): ₹28,000   Mahangai bhatta (DA): ₹6,200   Makaan kiraya bhatta (HRA): ₹8,400
Kul aay (Gross): ₹42,600
Katautiyan: PF ₹3,360 · Professional tax ₹200 · TDS ₹1,150
Shuddh vetan (Net pay): ₹37,890 — bank khaate mein jama kiya gaya."""),

("recipe", "lang", "hi-latn", """Dal Tadka banane ki vidhi (4 logon ke liye)
Saamagri: 1 cup arhar dal · 1 pyaaz · 2 tamatar · 1 chammach jeera · 4 lehsun ki kaliyan · 1/2 chammach haldi · namak swaad anusaar · 2 chammach ghee
Vidhi:
1. Dal ko dho kar haldi aur namak ke saath pressure cooker mein 3 seeti tak pakaayein.
2. Kadhai mein ghee garam karein, jeera aur lehsun daalein, phir pyaaz aur tamatar bhoonein.
3. Tadka dal mein milaayein, 5 minute ubaalein aur dhaniya se sajaayein."""),

# --- OCR noise -----------------------------------------------------------------
("receipt", "ocr", "en", """GREENLEAF MARKFT   St0re #2l4
l9/l0/2O26  l8:42   Ti1l 3
Banan as l.2kg        l.68
0at m1lk lL           2.lO
S0urdough 1oaf        3.5O
T0TAL                l6.23
V1SA ****88l2       l6.23  APPR0VED
Thank y0u f0r sh0pping w1th us"""),

("utility_bill", "ocr", "en", """C1TY P0WER & WATER   Acc0unt n0. 447l-OO98-22
Bi1ling peri0d: Ol Aug 2O26 - 3l Aug 2O26   Due date: 25 Sep 2O26
E1ectricity: 3O8 kWh x 0.268 = 82.54
Wat er: 9.4 m3 x 2.lO = l9.74
Stand1ng charges ll.2O   VAT 8.98
Am0unt due: l22.46  - c0llected by d1rect deb1t"""),

("transcript", "ocr", "en", """0FFIC1AL ACADEM1C TRANSCR1PT  Riverbend Un1versity
Student: Nad1a Far0uk   1D 2O2l-0884l   BSc C0mputer Sc1ence
Fa1l 2O23  CSl0l  Intr0 t0 Pr0gramming   4  A
Fa1l 2O23  MATHl4O Ca1culus 1           4  B+
Spr1ng 24  CS2Ol  Data Structures       4  A-
Cumu1ative GPA 3.7l"""),

# --- very short ------------------------------------------------------------------
("event_ticket", "short", "en", """ADMIT ONE — Westmarch FC vs Harbour Town · Sat 8 Nov 2026 · Kick-off 15:00 · North Stand, Block C, Row 12, Seat 7 · £28"""),

("vehicle_service_record", "short", "en", """MOT test result: PASS. Vehicle KX21 FLM, odometer 48,190 miles, tested 30/09/2026. Advisories: rear tyres close to legal limit. Expiry 29/09/2027."""),

("donation_receipt", "short", "en", """Thanks, Ana! Your £20 monthly gift to Ocean Rescue Trust (charity no. 1100442) was received on 1 Oct. Gift Aid adds £5."""),

# --- mixed signals: an email whose main content is a contract summary -> email --
("email_correspondence", "mixed", "en", """From: Gerald Finch <g.finch@example.com>
To: Priya Nair <priya.nair@example.com>
Subject: Tenancy renewal
Date: Mon, 19 Oct 2026 18:02

Hi Priya,
Hope you're well. Your tenancy at Flat 3 ends on 31 October. I'm happy to renew for another year at the same rent of £1,250 a month — just reply to say yes and I'll send the new agreement over for signing.
Also, the boiler service is booked for 3 November in the morning.
Best wishes, Gerald"""),
]
