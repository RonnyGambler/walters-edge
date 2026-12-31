# WolfEdge Webflow site — read-only audit

**Audit date:** 31 December 2026  
**Webflow site:** WolfEdge  
**Site ID:** `6b23b494a8a7d8b1d2202f0c`  
**Current site URL:** no custom domain was returned by Webflow. The site metadata returned `fullSiteCompiledAt: null`; public publication and live behavior could not be verified.  
**Scope:** read-only inspection of site metadata, saved pages, homepage component tree, site assets, custom fonts and Webflow audit endpoints. No site settings, content, components, assets, publishing or domains were changed.

## 1. Executive assessment

The Webflow project is a useful marketing-site starting point, but it is not yet aligned with WolfEdge's actual product maturity. The most important work is to remove or clearly label illustrative content, make claims evidence-backed, and separate the future public marketing site from the data-intensive prediction application.

The current product development priority is Soccer and Basketball/NBA. Other sports remain in the broader roadmap, but should not appear as currently supported live coverage.

## 2. Verified Webflow metadata

- Five saved pages: Home, Methodology, Legal Disclaimer, About, Style guide.
- No custom domains were returned.
- `fullSiteCompiledAt` was null in the site details response; a live published build was not verified.
- Primary locale is English; `enabled: false` was returned.
- Webflow data collection is disabled; no Google Tag IDs were returned.
- 39 assets are present in the asset library; all 39 were flagged as missing alt text.
- No custom fonts were registered.
- The invalid-style audit returned zero findings.
- The saved-site script diagnostic returned zero findings. This is not a speed test and does not establish that the site is fast.

## 3. Audit findings

### 3.1 SEO metadata

Webflow's saved-page settings audit returned seven findings:
- Style guide is missing a meta title.
- Style guide is missing a meta description.
- JSON-LD schema markup is missing on Home, Methodology, Legal Disclaimer, About and Style guide.

Recommended action:
- Give Style guide an intentional title/description or exclude it from indexing if it is only an internal design reference.
- Add only accurate, page-appropriate structured data after the brand/entity facts and public site details are confirmed. Do not add fabricated ratings, reviews, offers, prices or organization facts.
- Recheck page titles and descriptions after content alignment.

### 3.2 Accessibility

Home accessibility audit returned 14 duplicate-ID findings. The reported IDs occur in component paths and repeated component instances. Do not blindly change IDs inside reusable components: first inspect the component definitions and instances to distinguish genuine duplicate rendered IDs from audit artifacts. No missing accessible names, missing image alt or skipped heading levels were reported in this particular Home audit.

The site-wide asset audit returned 39 missing alt-text findings. Each image must be visually inspected and classified:
- meaningful image → concise, accurate alt text;
- decorative image → mark decorative;
- avoid inventing alt text from opaque asset filenames.

### 3.3 Homepage content and product truth

The saved Home component tree contains illustrative content:
- Placeholder matchups: `Team A vs Team B`, `Team C vs Team D`, etc.
- Placeholder odds such as 1.85 and 2.10.
- Placeholder analyst names including Alex, Taylor, Jamie and others.
- Hard-coded dates and times.
- Cards and event categories that include Football, NFL, MLB and NHL as well as Soccer/NBA.
- Marketing claims such as daily picks, suggested units, AI-powered insights and major-league coverage.

Required content policy:
- Never present placeholder matchups, odds, analysts, model output, unit sizes or schedules as real.
- Until live verified data is connected and approved, replace data-like sections with clearly labelled product previews, synthetic demo examples, or methodology explanations.
- Use “Soccer” for association football and “Basketball/NBA” where needed to avoid ambiguity with American football.
- Other sports can be described as planned roadmap scope, not active coverage.
- Do not claim an edge, profitability, validated calibration or predictive superiority without actual out-of-sample evidence.
- Do not advertise “suggested units” or bankroll outputs until the relevant risk policy and product functionality are validated.

### 3.4 Pricing and social proof

Home includes Starter, Pro and Elite plans with displayed monthly prices (`$19/mo`, `$29/mo`, `$49/mo`) and an annual price (`$39/mo`). No approved pricing/business model was found in the inspected project context. Treat these as unverified placeholders until the owner approves actual pricing and included functionality.

Methodology includes a testimonial attributed to “Taylor Brooks” and a “Sports analytics lead” role. No evidence of an authorized, genuine testimonial was provided in the inspected site. Remove it or replace it with a clearly labelled illustrative quote until a real testimonial and permission are confirmed.

About includes “Meet the analysts behind the edge” and claims about the team. Use actual team information only if confirmed; otherwise explain the methodology and engineering approach without inventing people or credentials.

### 3.5 Methodology and legal pages

Methodology currently uses generic marketing language about statistical models, market odds, bankroll principles and picks. It should be rewritten to accurately explain:
- probabilistic outputs and uncertainty;
- data freshness, source coverage and abstention;
- separate SOC and NBA engines/calibration;
- historical validation and out-of-sample limitations;
- qualitative context only when verified and incrementally validated;
- no guarantee of outcomes or profitability.

The Legal Disclaimer saved element tree contains only Navigation, a Content Header component and Footer. The header's current content is marketing copy (“A sharper edge on every pick”), not a full legal disclaimer. A complete, reviewed disclaimer is therefore a pre-publication blocker. It should cover informational/educational scope, uncertainty, no guarantees, data limitations, wagering risk, responsible gambling and jurisdiction-specific availability. Legal review is required before publication.

## 4. Recommended page architecture

| Page | Recommended purpose |
|---|---|
| Home | Product positioning, evidence-backed capabilities, clear demo/preview states, no invented picks or odds |
| Methodology | Actual SOC/NBA pipelines, evidence lineage, validation protocol, abstention and model limitations |
| About | WolfEdge mission and real team/company details, or a transparent product/engineering story |
| Legal Disclaimer | Complete reviewed legal and responsible-gambling disclosures |
| Style guide | Internal design reference; noindex or intentional metadata |

Future product application:
- Keep the data-intensive authenticated/interactive dashboard in the custom application and backend, with strict API contracts.
- Webflow is best suited to the public marketing, documentation and CMS layer.
- If integrated, Webflow should consume only approved, read-only public API projections. It must not become the prediction engine, source of truth, settlement system or a place to expose provider credentials/private data.
- A future integration must preserve the existing custom frontend/backend architecture and be evaluated separately from the current staging code work.

## 5. Performance and analytics limits

The saved-site script audit returned zero detected render-blocking external scripts, duplicate recognized libraries or GTM findings. It does not measure:
- actual page load times;
- Core Web Vitals;
- Lighthouse;
- image transfer weight in a published page;
- font loading behavior;
- animation or layout shift behavior;
- mobile performance on a real published URL.

The asset inventory contains 39 AVIF assets. Asset sizes and variants should be checked against actual page usage before recommending compression or claiming a speed improvement. No assets were compressed or replaced. The site has no custom fonts registered; this does not prove that no externally loaded fonts are used.

## 6. Priority plan

1. **P0 content integrity:** remove/label placeholder data, unverified pricing, fictional testimonials and unsupported claims.
2. **P0 legal:** write and review a complete disclaimer before any public release.
3. **P1 accessibility:** inspect the 14 duplicate-ID findings in component context; classify all 39 assets and provide accurate alt text or decorative status.
4. **P1 SEO:** decide Style guide indexing; add accurate metadata and suitable structured data.
5. **P1 product architecture:** use Webflow for marketing/docs only; keep live model and data workflows in the custom WolfEdge application/backend.
6. **P2 performance:** after a publishable preview is available, inspect asset delivery, fonts and responsive behavior; then run external lab/field performance measurement on an actual URL.

## 7. Change and publication boundary

This audit is read-only. It did not edit Webflow, change styles/components, upload/delete/compress assets, change SEO metadata, enable analytics, add custom code, publish, connect a domain or deploy anything. It also did not alter GitHub `main`, merge PR #6, call sports providers, run backfills or activate models.

Next implementation should begin with content architecture and truthful demo states, then legal/accessibility/SEO corrections. Webflow changes and publication should be staged and verified separately from the WolfEdge backend PR.
