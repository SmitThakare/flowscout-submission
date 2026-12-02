# Segment configs

The agent loads ONE active segment config. Segment logic lives here, not in code.

## ACTIVE SEGMENT: Home Robotics & Connected Durables
- **Covers:** robot lawn mowers, robot vacuums, smart home devices
- **Demo brands (company mode):** Navimow (Segway Navimow) → Husqvarna Automower → Mammotion; vacuum swap: Roborock
- **Seed companies (segment mode):** Segway Navimow, Husqvarna Automower, Mammotion, Worx Landroid, EcoFlow Blade, Dreame, Roborock, iRobot, Ecovacs, SharkNinja
- **Discovery queries (segment mode, added to seeds then deduped):** `robot lawn mower brands {year}`, `robot vacuum brands {year}`, `smart home device brand launch {year}`, `robot mower Home Depot OR Lowe's {year}`, `robot vacuum CES {year}`
- **Discovery filter:** must sell consumer hardware in this segment in the US or EU; skip resellers and component suppliers
- **Nearest Flowcode industries:** Tech & Telco, Retail & CPG
- **Pain (why):** sold through retailers (Home Depot, Lowe's, Best Buy, Amazon) → brand doesn't meet the shopper before purchase; battery-powered → EU battery QR rule (Feb 18, 2027); fast launch cycles (CES, IFA)
- **Lead use case:** pre-purchase / retail — shelf & display QR → FlowHub (yard/home-size fit quiz, comparison, demo video, local dealer) → FlowID captures shopper before they own the app
- **Other touchpoints:**
  - Box + device: setup video, app download, warranty registration, accessories (blades, garage, filters), seasonal service reminders
  - Events & dealers: CES/IFA booths, dealer showrooms → lead capture
  - Pro fleets: landscaper / fleet management sign-ups
  - TV/CTV & social: attribute launch campaigns
- **Flowcode products:** Flowcodes, GS1 Code Templates, FlowHubs, FlowID, Smart Rules (retailer, region, season, model), 2-way CRM sync, Conversion Pixel
- **Value to customer:** capture shoppers pre-purchase, higher registration, accessory + consumable revenue, recall reach, retail attribution by store/display
- **Value to Flowcode:** new segment (no public presence); multi-retailer + multi-model = many workspaces; consumables = repeat FlowIDs
- **Known catch:** app already knows owners after setup → lead with pre-purchase + retail; lower unit volume than CPG; seasonal (mowers)
- **Dated triggers (name | date | source | what in an idea links to it):** CES 2027 | 2027-01-06 | https://www.ces.tech/ | CES 2027; GS1 Sunrise 2027 | 2027-12-31 | https://www.flowcode.com/blog/sunrise-2027-what-gs1s-mandate-means-for-every-cpg-brand | GS1|Sunrise 2027
- **Segment triggers (id | name | official source | source date | exact quote on that page | applies if: patterns that must all match one shipped claim, joined by " & "):** eu-battery-qr | EU Batteries Regulation: battery labels with a QR code | https://environment.ec.europa.eu/news/new-law-more-sustainable-circular-and-safe-batteries-enters-force-2023-08-17_en | 2023-08-17 | A QR code will provide access to a digital passport with detailed information on each battery | \b(France|French|Germany|German|European Union|EU|Europe Division|Italy|Spain|Netherlands)\b & mower|robot; gs1-sunrise-2027 | GS1 Sunrise 2027: retail checkouts reading 2D codes such as QR | https://www.gs1us.org/industries-and-insights/by-topic/sunrise-2027 | none | This initiative supports retailers to ensure their point-of-sale (POS) systems can read and process these next-generation data-packed codes | \b(Amazon|Walmart|Home Depot|Lowe'?s|Best Buy|Costco|Target|Tractor Supply)\b; ces-2027 | CES 2027, January 6-9, Las Vegas | https://www.ces.tech/ | none | Registration for CES 2027 is now open! | \bCES\b
  - Verified Nov 29, 2026 with the project fetcher (quote found on the page). Dropped: the Feb 18, 2027 start date of the EU battery QR label (EUR-Lex refuses automated fetches, so the official text could not be checked) and a spring 2027 mowing season (no official page).
- **Must-cover queries (channel | query, always in the plan; {name} and {year} filled in):** ads_social | {name} cashback OR rebate OR "user-generated" UGC campaign {year}; retail | {name} dealer OR "in-store pickup" OR "online-to-offline" program {year}; people | {name} press release "said" "general manager" OR "channel" OR "dealer" OR "e-commerce" OR "product marketing" {year}; people | {name} speaker OR keynote OR interview CES OR IFA OR "Equip Exposition" OR GaLaBau marketing OR sales {year}
- **Signals to look for:** product launches, retail partnerships/placements, trade shows, promos/seasonal campaigns, new markets, pro/fleet programs, recalls, sustainability/battery compliance

## OTHER SEGMENTS (switchable)
| Segment | Pain | Key touchpoints | Flowcode product |
|---|---|---|---|
| Retail & CPG | Retailer owns shopper | Packaging, displays, direct mail | ShopperHub, GS1 codes |
| Sports & Entertainment | Fan data blind spots | Stadium, broadcast/CTV, seats | FanHub, Seat Tags |
| Media & Agency | Offline media hard to measure | OOH, TV/CTV, print | MediaHub, Conversion Pixel |
| Travel & Hospitality | Loyalty at high-intent moments | In-room, seatback, check-in, signage | GuestHub, location routing |
| Healthcare & Pharma | Patient/provider friction | Clinic, field sales, inserts | MedHub, HIPAA infra |
| Financial Services | Measure mail, grow applications | Branch, direct mail, events | FlowCards, 1:1 codes |
| Automotive | Attribute TV/events to dealer visits | Showroom, events, TV | AutoHub, VIN-level codes |
| Tech & Telco | Activation, attribution | Packaging, stores, CTV | FlowHub (setup, warranty), Smart Rules |
| Beauty & Personal Care (untapped) | Retailer owns shopper, counterfeits | Box, inserts, retail | ShopperHub, GS1, Smart Rules |
| Beverage Alcohol (untapped-ish) | Three-tier system hides drinkers | Bottle/can, events, bars | FlowHub + age gate, FlowID |
