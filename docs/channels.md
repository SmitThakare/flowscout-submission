# Research channels

## Contents
- Channels and example queries
- Tools (MVP vs scale)

## Channels and example queries
| Channel | Example query | Typical touchpoint |
|---|---|---|
| Newsroom / site | `site:{domain} news OR press` | website, product pages |
| Press releases | `"{company}" press release {year}` | launch campaigns |
| Product launches | `"{company}" launch OR unveils {year}` | packaging, box, device |
| Events | `"{company}" CES OR IFA OR booth {year}` | events, trade shows |
| Retail | `"{company}" Home Depot OR Best Buy OR Lowe's OR Amazon` | shelf, display, listing |
| Ads / social | `"{company}" campaign OR commercial OR ad {year}` | TV/CTV, social, OOH |
| Partnerships | `"{company}" partnership OR sponsor {year}` | sponsorships, co-marketing |
| Hiring | `"{company}" jobs marketing OR retail` | signals of new initiatives |
| Case studies | `"{company}" case study OR customer story OR success story` `"{company}" dealer OR installer OR landscaper OR retailer case study` | customer stories, retailer displays, dealer showrooms, installer handover |
| People | `"{company}" CEO OR president OR founder said` `"{company}" head of marketing North America` `"{company}" general manager Europe interview {year}` `"{company}" sponsorship partnership director` `"{company}" ecommerce director` `"{company}" spokesperson press release {year}` `"{company}" keynote speaker conference {year}` | press quotes, speaker pages, leadership pages |

People rules: public, work-related sources only (press-release quotes, news interviews, conference speaker pages, company leadership pages); never emails, phone numbers or personal profiles. Plan up to 5 queries, one per buying role: (a) executives and marketing/brand leadership (CEO, President, Founder, CMO, VP/Head of Marketing, Brand Director) — press releases usually quote the CEO, so include "said" to find quotes, (b) retail/channel and dealer (Head of Channel, Retail Partnerships, Dealer Development), (c) partnerships and sponsorships, (d) e-commerce / DTC / CRM / growth and product marketing, (e) regional GMs and sales heads (North America, EU, UK).

## Tools
| Need | MVP | Scale |
|---|---|---|
| Search | Claude web search tool | Tavily / Exa / SerpApi |
| Fetch + parse | httpx + trafilatura | Firecrawl |
| News | Google News RSS | GDELT / NewsAPI |
| Press | Newsroom + PR Newswire RSS | Business Wire feeds |
| Citations | URL + date + quote | Wayback Machine snapshot |
