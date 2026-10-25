# Synthetic test documents, batch D. Every name, number and address is invented.

DOCS = [
("quality_inspection_report", "easy", "en", """QUALITY INSPECTION REPORT — QIR-2026-1144
Product: HX-40 Hydraulic Pump Assembly   Batch: B2610-07   Quantity inspected: 80 of 400 (AQL 1.0, level II)
Checks: dimensional (shaft Ø, flange holes), pressure test at 275 bar for 60 s, leak test, visual finish.
Results: 78 pass; 2 fail — weeping at outlet port seal (non-conformance NC-311).
Disposition: batch accepted after 100% re-test of outlet seals; supplier corrective action requested.
Inspector: K. Ilić   Date: 14 Oct 2026"""),

("energy_audit", "easy", "en", """Energy Audit Report — Westbrook Industrial Park, Unit 4
Site energy use (12 months): electricity 412 MWh; gas 268 MWh; annual cost £152,400.
Main consumers: compressed air (31%), space heating (27%), lighting (14%).
Recommendations:
1. Repair compressed-air leaks — saving 38 MWh/yr, cost £2,000, payback 4 months.
2. Replace high-bay lighting with LED and sensors — saving 41 MWh/yr, payback 2.1 years.
3. Install heat recovery on compressors — saving 60 MWh gas/yr, payback 3 years.
Total potential saving: 21% of energy cost."""),

("construction_contract", "easy", "en", """BUILDING CONTRACT FOR HOME RENOVATION
Owner: Priya Nair. Contractor: Oakbeam Builders Ltd.
Works: single-storey rear extension (24 m²) and kitchen refit at 18 Elm Grove, as shown in drawings A-01 to A-07.
Contract sum: £68,500 including VAT. Payments: 10% deposit, then monthly valuations, 5% retention released 6 months after completion.
Start date: 5 January 2027. Completion: 18 weeks. Delay damages: £150 per week.
The Contractor shall comply with building regulations and hold public liability insurance of £5m."""),

("building_inspection", "easy", "en", """BUILDING SURVEY REPORT — 22 Orchard Close, Ashby
Inspection date: 30 July 2026   Surveyor: D. Marsh MRICS   Property type: 1960s semi-detached house
Roof: concrete tiles in fair condition; some slipped tiles to rear slope — repair recommended (category 2).
Walls: cavity brick; minor cracking above kitchen window, not structural.
Damp: elevated readings at base of hallway wall; investigate gutter leak (category 2).
Electrics: consumer unit dated, no RCD protection — urgent rewire inspection (category 3).
Overall: no significant structural defects found."""),

("vehicle_registration", "easy", "en", """VEHICLE REGISTRATION CERTIFICATE (V5C)
Registration number: KX21 FLM   Date of first registration: 12 03 2021
Registered keeper: Peter Ashdown, 9 Willow Road, Ashby
Make: VOLTARA   Model: CITY 5 HATCH   Colour: GREY   Body type: hatchback
VIN/Chassis: VLT5H2210KX448812   Engine size: 1,198 cc   Fuel: petrol   CO2: 112 g/km
Taxation class: petrol car. Keep this document safe; it is not proof of ownership."""),

("vehicle_service_record", "easy", "en", """MILLWAY GARAGE — Service Invoice & Record   Job no. 22817
Vehicle: KX21 FLM, Voltara City 5   Mileage: 48,210   Date: 02 Oct 2026
Work carried out: full annual service — engine oil and filter, air filter, pollen filter, spark plugs; brake fluid replaced; front brake pads replaced (worn to 2 mm).
Checks: tyres 5 mm all round, lights OK, battery tested OK.
Next service due: 60,000 miles or Oct 2027.
Parts £214.60   Labour £180.00   Total £394.60"""),

("crop_report", "easy", "en", """Harvest Report — Brookfield Farm, Season 2026
Winter wheat: 84 ha, yield 8.6 t/ha (5-yr average 8.1), protein 12.4%, sold to mill at £186/t.
Spring barley: 40 ha, yield 6.1 t/ha, malting quality achieved on 70%.
Oilseed rape: 32 ha, yield 3.2 t/ha; flea beetle damage on the north field.
Soil: pH tested on 12 fields — lime required on 3 fields (pH < 6.0).
Weather: dry June reduced barley grain fill; harvest completed 28 August."""),

("environmental_assessment", "easy", "en", """Environmental Impact Assessment — Non-Technical Summary
Project: Ridgeway Wind Farm (12 turbines, 50 MW), County Westmarch
Landscape and visual: turbines visible from 4 of 15 viewpoints; mitigation by layout changes.
Ecology: two bat species recorded; turbines to be curtailed at low wind speeds in summer nights.
Noise: predicted levels at nearest homes below 35 dB(A) at night.
Carbon: expected to avoid 61,000 tonnes CO2 per year.
Conclusion: no significant residual effects after mitigation."""),

("recipe", "easy", "en", """Creamy Mushroom Risotto (serves 4)
Ingredients: 300 g arborio rice · 400 g chestnut mushrooms, sliced · 1 onion, finely chopped · 2 garlic cloves · 1.2 L hot vegetable stock · 120 ml white wine · 40 g butter · 50 g parmesan
Method:
1. Fry the onion in half the butter for 5 minutes; add garlic and mushrooms and cook until golden.
2. Stir in the rice for 1 minute, then add the wine and let it bubble away.
3. Add stock a ladle at a time, stirring, for 18–20 minutes until creamy.
4. Stir in remaining butter and parmesan. Season and serve."""),

("news_article", "easy", "en", """Floods close main road as river bursts its banks
By Carys Llewellyn, Westmarch Gazette — 22 October 2026
Harbour Road was closed on Tuesday after the River Wend burst its banks following 48 hours of heavy rain.
Firefighters rescued two people from a stranded car near Mill Lane. No injuries were reported.
The Environment Agency has issued three flood warnings for the area, and residents near the quay have been told to move valuables upstairs.
The council said the road would reopen once the water had receded and the surface had been checked."""),

("book_manuscript", "easy", "en", """CHAPTER THREE — The Lighthouse Keeper's Daughter
The storm had been building since noon, and by the time Elsie climbed the spiral stairs the windows were streaming with rain.
"You shouldn't be up here," her father said, without turning from the lamp.
She watched the beam sweep out over the black water, once, twice, and on the third pass she saw it: a small boat, lights out, drifting towards the rocks.
"Father," she whispered. "Look."
He looked, and for the first time in her life Elsie saw him afraid."""),

("event_ticket", "easy", "en", """E-TICKET — THE NORTHERN LIGHTS ORCHESTRA: WINTER GALA
Venue: Westmarch Concert Hall   Date: Saturday 13 December 2026   Doors 18:30 · Start 19:30
Section: Stalls   Row: H   Seat: 14
Ticket holder: Imogen Tate   Price: £42.50 (incl. booking fee)
Order no. WCH-778104
Please present this ticket (printed or on your phone) at the entrance. No re-admission. ▇▇ ▇ ▇▇▇ ▇ (QR code)"""),

("training_plan", "easy", "en", """10K Training Plan — 8 weeks (beginner-intermediate)
Week 1: Mon rest · Tue easy run 4 km · Wed strength 30 min · Thu intervals 6 × 400 m · Sat long run 6 km
Week 2: Tue easy 5 km · Thu tempo 3 km · Sat long run 7 km
Week 3: Tue easy 5 km · Thu intervals 5 × 800 m · Sat long run 8 km
... Week 7: Tue easy 6 km · Thu tempo 5 km · Sat long run 11 km
Week 8 (taper): Tue easy 4 km · Thu 3 × 1 km at race pace · Sun RACE DAY 10 km
Warm up 10 minutes before every session; stretch afterwards."""),

("donation_receipt", "easy", "en", """Thank you for your generous gift!
Riverbend Food Bank — Registered Charity No. 1144871
Donor: Lewis Brandt   Date received: 01 October 2026   Amount: £150.00   Method: online card payment
Gift Aid: declared — we can claim an extra £37.50 from the tax authority at no cost to you.
No goods or services were provided in exchange for this donation.
Your gift will provide around 180 emergency meals for local families. Receipt no. RFB-2026-08812"""),

("religious_text", "easy", "en", """Sunday Service — St. Columba's Parish Church — 26 October 2026
Opening hymn: "Be Thou My Vision"
Readings: Micah 6:6–8; Luke 18:9–14
Sermon: "What does the Lord require of you?" — Rev. Agnes Muir
Reflection: true faith is shown not in public displays of piety but in justice, mercy and humility before God...
Prayers of intercession · The Lord's Prayer · Closing hymn: "Amazing Grace"
Tea and coffee in the hall after the service. All welcome."""),

("personal_letter", "easy", "en", """Dear Gran,
Thank you so much for the birthday card and the lovely knitted scarf — it's already keeping me warm on my walk to lectures!
University is going well. I've joined the climbing club and made some good friends on my corridor. The food in halls isn't as good as yours though.
I'll be home for Christmas on the 19th, and I can't wait to see you and hear all the news from the village.
Lots of love,
Nadia xx"""),

("email_correspondence", "easy", "en", """From: Lena Hoffmann <lena.hoffmann@kestrel-example.com>
To: Ravi Menon <ravi.menon@kestrel-example.com>
Cc: IT Onboarding
Subject: RE: Laptop and access for your first day
Date: Tue, 20 Oct 2026 09:14

Hi Ravi,
Your laptop will be ready at reception on 4 January from 9:00. IT will set up your accounts the Friday before, and you'll receive a temporary password by SMS.
Let me know if you need anything else before you start.
Best, Lena

> On Mon, 19 Oct 2026, Ravi Menon wrote:
> Hi Lena, could you confirm what equipment I'll get on day one?"""),

("meeting_minutes", "easy", "en", """Website Relaunch — Weekly Project Meeting
Date: 21 Oct 2026   Attendees: S. Mendez (chair), J. Pike, T. Whitaker, A. Bello   Apologies: R. Kemp
1. Design status: homepage designs approved; product pages 80% done.
2. Content: blog migration delayed; T. Whitaker to chase copywriter.
3. Launch date: kept at 1 December.
Actions:
• J. Pike — deliver product page designs by 28 Oct
• T. Whitaker — content migration plan by 24 Oct
• A. Bello — book load testing slot
Next meeting: 28 Oct, 10:00."""),

("project_plan", "easy", "en", """Project Plan — CRM Migration
Objective: move all customer records from the legacy CRM to Salesbase by 31 March 2027 with no data loss.
Scope: 120,000 contacts, 18,000 accounts, 5 years of activity history; integrations with email and billing.
Milestones: M1 data mapping complete — 30 Nov · M2 test migration — 15 Jan · M3 user training — 28 Feb · M4 go-live — 21 Mar
Roles: sponsor — Head of Sales; project manager — S. Banerjee; technical lead — R. Dale.
Risks: data quality in legacy system (high); integration delays (medium).
Budget: £94,000."""),

("status_report", "easy", "en", """Weekly Status Report — CRM Migration — week ending 23 Oct 2026
Overall status: AMBER
Progress this week: data mapping 70% complete (target 75%); billing integration design approved.
Issues: duplicate contacts in the legacy system are higher than estimated (≈ 14%).
Next week: finish account mapping; start de-duplication rules.
Risks: M1 milestone may slip by one week.
Decisions needed: approve two extra days of contractor time for de-duplication."""),

("request_for_proposal", "easy", "en", """REQUEST FOR PROPOSAL — RFP No. WM-2026-044: Managed IT Support Services
Issued by: City of Westmarch, Procurement Office   Issue date: 15 October 2026
The City invites qualified suppliers to submit proposals for managed IT support for 600 staff across 9 sites.
Scope: service desk 08:00–18:00, on-site support, device management, patching and security monitoring.
Contract term: 3 years with an option to extend by 2 years.
Evaluation: quality 60%, price 40%. Submission deadline: 20 November 2026, 12:00 via the e-tendering portal.
Clarification questions by 6 November."""),

("drug_leaflet", "easy", "en", """PACKAGE LEAFLET: INFORMATION FOR THE USER
Cetirelief 10 mg film-coated tablets (cetirizine dihydrochloride)
Read all of this leaflet carefully before you start taking this medicine.
1. What Cetirelief is and what it is used for: an antihistamine for hay fever and itchy skin rash (urticaria).
2. Do not take if you are allergic to cetirizine or have severe kidney disease.
3. How to take: adults and children over 12 — one tablet once a day.
4. Possible side effects: tiredness, dry mouth, headache (may affect up to 1 in 10 people).
5. Store below 30 °C. Keep out of the sight and reach of children."""),

("pet_health_record", "easy", "en", """Willowbank Veterinary Clinic — Pet Vaccination & Health Record
Pet: Biscuit   Species: dog   Breed: border terrier   Sex: female (neutered)   DOB: 05/2022   Microchip: 900 0000 4412 771
Owner: Iris Molloy
Vaccinations: DHP booster 12/09/2026 (next due 09/2029) · Leptospirosis 12/09/2026 (next due 09/2027) · Kennel cough 12/09/2026
Parasite control: flea and worm treatment monthly.
Weight: 7.8 kg. Notes: dental tartar grade 1 — review at next visit. Vet: M. O'Neill MRCVS"""),

("police_report", "easy", "en", """WESTMARCH POLICE — CRIME REPORT   Crime ref.: WP/26/118842
Offence: theft from motor vehicle   Date/time: between 22:00 on 18 Oct and 07:00 on 19 Oct 2026
Location: on-street parking, Willow Road, Ashby
Victim: Peter Ashdown   Reporting officer: PC 4471 Hale
Account: the victim's car was found with the rear passenger window smashed; a laptop bag was taken from the back seat.
Evidence: no CCTV in the street; door-to-door enquiries made.
Status: filed pending further information. Victim given crime reference for insurance."""),

("user_manual", "easy", "en", """BREWMATE 3000 Coffee Machine — User Manual
Safety: do not immerse the machine in water. Unplug before cleaning.
Getting started:
1. Rinse the water tank and fill to the MAX line.
2. Press the power button; the lights flash while the machine heats up (about 30 seconds).
3. Place a cup under the spout, insert a capsule and close the lever.
4. Press the small cup button for espresso or the large cup button for lungo.
Descaling: when the orange light comes on, run the descaling programme (see page 12).
Troubleshooting: no coffee comes out → check the water tank and that the capsule is pierced."""),
]
