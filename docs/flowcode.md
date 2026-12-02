# Flowcode — what it is and sells

Source: flowcode.com product, industry, customer-story and feature-release pages (read Nov 2026).

## In one line
Flowcode turns physical and digital touchpoints (packaging, TV/CTV, events, OOH, mail, retail, social) into personalized, trackable experiences and syncs first-party customer data into the brand's CRM.

## End-to-end flow
touchpoint → scan/click → identify (FlowID) → personalize (Smart Rules) → capture data → sync to CRM → measure ROI

## Products
| Product | What it does |
|---|---|
| Flowcodes® | Branded, dynamic QR codes; editable after printing; AI design engine; bulk creation for print/packaging |
| FlowURLs™ | Branded, trackable short links that capture identity at each click; UTM management |
| FlowHubs™ | Mobile hubs ("personalized mobile experience routers"); variants: ShopperHub, FanHub, MediaHub, GuestHub, MedHub, AutoHub |
| FlowID | Persistent first-party identity across every connection; LTV, conversions, activity, custom properties; primary identifier can be email, loyalty ID, hashed email. Also the billing unit. |
| Smart Rules | Route each person by device/OS, location, time, loyalty tier, LTV, audience |
| SmartFlow | AI-driven real-time testing of landing experiences |
| Audience Builder | Build audiences from contact fields and behavior; push to CRM |
| 2-way CRM sync | HubSpot, Salesforce, Marketo, Snowflake, Mailchimp, Adobe, Zapier, Okta, Microsoft 365 |
| Conversion Pixel / Shopify Revenue Pixel | Attribute off-platform conversions and purchases back to touchpoints |
| GS1 Code Templates | GS1 Digital Link 2D codes: scan at retail checkout AND open a Flowcode experience (Sunrise 2027) |
| Workspaces + Enterprise Governance | Parent-child structure: HQ keeps master data control, each brand runs its touchpoints |
| API / Dev Portal | Bulk code updates (300 at a time), PURLs at scale |
| Industry extras | FlowCards (finance), VIN-Level Flowcodes (auto), Seat Tags (sports), Location-based routing (travel), HIPAA infra (health) |

Also called (synonyms on flowcode.com, mapped by code in `flowscout/catalog/knowledge.py` PRODUCT_SYNONYMS after extraction): Flowpage → FlowHubs™; Flowpages → FlowHubs™; Flowtag → Flowcodes®; Flowtags → Flowcodes®; Data Properties → FlowID; Data Property → FlowID; Seat Tags → Industry extras; Seat Tag → Industry extras. Not a product line (platform analytics, ignored): Flowlytics, Analytics, Custom Dashboards, Custom Dashboard. FlowHub variants are the industry "<X>Hub" names only; Hub Builder and Internal/External FlowHub are FlowHub features, and Flowtag is a Flowcodes® form factor.

## Channel → product defaults
Fixed layers for the channel matrix; crawled product profiles and customer-story usage chains add channels and evidence.

| Layer | Products | Channels |
|---|---|---|
| physical | Flowcodes®, GS1 Code Templates | packaging, print, OOH, TV/CTV on-screen, events, retail shelf, direct mail, hang tags |
| digital | FlowURLs™ | email, SMS, social, creator/influencer, listings, CTV/streaming descriptions, podcasts, web |
| destination | FlowHubs™, SmartFlow | mobile hub per industry |
| identity | FlowID, Smart Rules, Audience Builder, 2-way CRM sync, Conversion Pixel / Shopify Revenue Pixel | identity, personalization and data layer |
| platform | Workspaces + Enterprise Governance, API / Dev Portal | multi-brand governance, bulk and API |

FlowHub variants by industry (inferred from variant names, not sourced): Retail & CPG → ShopperHub; Sports & Ent → FanHub; Media → MediaHub; Travel → GuestHub; Healthcare → MedHub; Auto → AutoHub

## Their words (use these)
"connections" (not scans), "touchpoints", "experience network", "offline-to-online attribution", "first-party identity", "mobile conversion funnels", "permanent infrastructure", "system of record for every physical touchpoint", "go live in days", "Our team handles setup. You handle growth."
Stats they cite: 1B+ connections · 75%+ of Fortune 500 · 20,000+ businesses

## Business model
- Mainly enterprise subscriptions (Flowcode 2), annual or multi-year
- Priced by workspaces + monthly FlowIDs (identified people)
- AWS Marketplace "Enterprise Elite" list price is $144K/yr for 20 workspaces and 20K FlowIDs/month (public list price). Negotiated enterprise prices and smaller tiers are not public.
- Setup, design, customer success bundled in
- Self-serve: Free, Pro Plus ($25/mo), Growth ($250) — mostly lead gen
- Revenue not public; third-party estimates ~$21–27M/yr, ~120–170 employees (estimates)
- Growth levers: (1) more accounts, (2) more FlowIDs per account, (3) less setup time per account

## Proof (their published results)
- Love Corn: 62% CRM conversion via packaging; 27k new customers
- Waterpik: 5x original goal; 76% conversion
- Lunchables: +22% sales; 50% campaign conversion
- Welch's: 14k fans from one box
- NFL Shop: $25k revenue; 10k connections in 60 seconds
- CLEAR: 7,000+ Flowcodes; 1.2M+ scans
- ESPN Fan House "powered by Flowcode" (June 2026)
- Customer stories by industry: Retail & CPG 9, Sports & Ent 6, Tech & Telco 2, Travel 1, Healthcare 1, Media/Finance/Auto 0

## 2026 product releases (from Feature Release Log)
GS1 Code Templates, Shopify Revenue Pixel, Custom Dashboards, Change Primary Identifier, Smart Rules for Modules, FlowID HubSpot/Marketo sync, Bulk API updates. No public AI-agent/MCP features yet → AI prebuild engine is internal (this role).

## Why now
GS1 Sunrise 2027: retail is moving from UPC to 2D codes; checkouts should scan them by end of 2027. Fewer than 20% of brands were actively planning as of Feb 2026 (Amazon informal poll).
