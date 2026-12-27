# Problem Statement: Mutual Fund FAQ Assistant (Facts-Only Q&A)

This document captures the full problem statement for the Mutual Fund FAQ Assistant project. It preserves the original requirements and organizes them as implementation context for design, development, evaluation, and delivery.

---

## 1. Overview

The objective of this project is to build a **facts-only FAQ assistant** for mutual fund schemes, using **Groww** as the reference product context.

The assistant answers **objective, verifiable queries** related to mutual funds by retrieving information exclusively from **official public sources**, such as:

- AMC (Asset Management Company) websites
- AMFI (Association of Mutual Funds in India)
- SEBI (Securities and Exchange Board of India)

The system must **strictly avoid** providing investment advice, opinions, or recommendations.

Every response must:

- Include a **single, clear source link**
- Adhere to defined constraints around **clarity, accuracy, and compliance**

The product intent is a trustworthy, transparent, and compliant assistant that prioritizes **accuracy over intelligence**.

---

## 2. Objective

Design and implement a lightweight **Retrieval-Augmented Generation (RAG)** based assistant that:

1. Answers factual queries about mutual fund schemes
2. Uses a curated corpus of official documents
3. Provides concise, source-backed responses

RAG is the required architectural approach: answers must be grounded in retrieved source material rather than generated from model knowledge alone.

---

## 3. Target Users

The assistant is intended for:

| User group | Need |
|---|---|
| Retail investors | Compare mutual fund schemes using factual, verifiable information |
| Customer support teams | Handle repetitive mutual fund queries with consistent, source-backed answers |
| Content teams | Handle repetitive mutual fund queries without introducing advisory language |

---

## 4. Scope of Work

### 4.1 Corpus Definition

- Select **one** Asset Management Company (AMC).
- Use the following Groww URLs as the scheme data references. The listed examples cover large-cap, flexi-cap, and ELSS style coverage; the actual URLs provided are HDFC schemes:

| Scheme | Groww URL |
|---|---|
| HDFC Mid Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| HDFC Small Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| HDFC Large Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| HDFC Silver ETF FoF Direct Growth | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| HDFC Multi Cap Fund Direct Growth | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

**Corpus context:**

- The selected AMC implied by these URLs is **HDFC Mutual Fund**.
- The corpus should cover these five schemes.
- Groww is the **reference product context** and the source of the scheme URLs.
- Retrieved answer content and citations must still come from **official public sources** (AMC, AMFI, SEBI). Third-party blogs and aggregator websites must not be used as answer sources.

### 4.2 FAQ Assistant Requirements

The assistant must answer **facts-only queries**, such as:

- Expense ratio of a scheme
- Exit load details
- Minimum SIP amount
- ELSS lock-in period
- Riskometer classification
- Benchmark index
- Process to download statements or capital gains reports

These examples define the expected query class: scheme attributes, statutory or scheme-rule facts, and official process steps.

**Response rules:**

| Rule | Requirement |
|---|---|
| Length | Each response is limited to a maximum of **3 sentences** |
| Citation | Each response includes **exactly one** citation link |
| Freshness footer | Each response includes: `Last updated from sources: <date>` |

### 4.3 Refusal Handling

The assistant must **refuse** non-factual or advisory queries, such as:

- “Should I invest in this fund?”
- “Which fund is better?”

Refusal responses must:

1. Be polite and clearly worded
2. Reinforce the facts-only limitation
3. Provide a relevant educational link (for example, an AMFI or SEBI resource)

Refusal is a required product behavior. Advisory, comparative, or recommendation-seeking questions are out of scope for answering and must be declined.

### 4.4 User Interface (Minimal)

The solution should include a simple interface with:

- A welcome message
- Three example questions
- A visible disclaimer: **“Facts-only. No investment advice.”**

The interface is intentionally minimal. The success bar is a clean, usable FAQ experience, not a full investment platform.

---

## 5. Constraints

### 5.1 Data and Sources

- Use only official public sources: **AMC, AMFI, SEBI**
- Do not use third-party blogs or aggregator websites

### 5.2 Privacy and Security

Do not collect, store, or process:

- PAN or Aadhaar numbers
- Account numbers
- OTPs
- Email addresses or phone numbers

The assistant is a public FAQ tool. It must not request or handle personal financial identity data.

### 5.3 Content Restrictions

- No investment advice or recommendations
- No performance comparisons or return calculations
- For performance-related queries, provide a link to the **official factsheet only**

Performance questions are a special case: the assistant must not compute, compare, or interpret returns. It may only point the user to the official factsheet.

### 5.4 Transparency

- Responses must be short, factual, and verifiable
- Every answer must include a source link and last updated date

---

## 6. Expected Deliverables

### 6.1 README Document

The README must include:

- Setup instructions
- Selected AMC and schemes
- Architecture overview (RAG approach)
- Known limitations

### 6.2 Disclaimer Snippet

The product must surface this disclaimer:

> Facts-only. No investment advice.

---

## 7. Success Criteria

The solution is successful when it demonstrates:

1. Accurate retrieval of factual mutual fund information
2. Strict adherence to facts-only responses
3. Consistent inclusion of valid source citations
4. Proper refusal of advisory queries
5. A clean, minimal, and user-friendly interface

---

## 8. Summary

The goal is to build a trustworthy, transparent, and compliant mutual fund FAQ assistant that prioritizes accuracy over intelligence.

The system should ensure that users receive only verified, source-backed financial information, without any advisory bias or speculative content.

---

## 9. Implementation Context Derived from the Problem Statement

This section restates the problem statement as working context for building the system. It does not add new product requirements.

### 9.1 Product Boundary

The assistant is a **facts-only retrieval system**, not an advisor, recommender, or portfolio tool.

| In scope | Out of scope |
|---|---|
| Factual scheme attributes (expense ratio, exit load, SIP minimum, lock-in, riskometer, benchmark) | Investment advice or recommendations |
| Official process guidance (statements, capital gains reports) | “Which fund is better?” style comparisons |
| Source-backed answers with one citation and a last-updated footer | Performance comparisons or return calculations |
| Polite refusal of advisory queries, with an educational AMFI/SEBI link | Collecting PAN, Aadhaar, account numbers, OTPs, email, or phone |
| Minimal UI with welcome text, three example questions, and disclaimer | Using blogs or aggregator sites as answer sources |

### 9.2 Required Answer Contract

A valid factual answer must satisfy all of the following:

1. Grounded in retrieved official source content
2. At most 3 sentences
3. Exactly one citation link
4. Footer: `Last updated from sources: <date>`
5. No advice, opinion, ranking, or recommendation

A valid refusal must satisfy all of the following:

1. Polite and clearly worded
2. States the facts-only limitation
3. Includes a relevant educational link (AMFI or SEBI)

### 9.3 Corpus and Source Context

- **Reference product:** Groww
- **Selected AMC:** HDFC Mutual Fund (from the provided scheme URLs)
- **Schemes in scope:** Mid Cap, Small Cap, Large Cap, Silver ETF FoF, and Multi Cap (all Direct Growth)
- **Allowed answer sources:** AMC websites, AMFI, SEBI
- **Disallowed answer sources:** third-party blogs and aggregator websites

Groww URLs identify the schemes to cover. Official AMC / AMFI / SEBI documents remain the sources used to answer and cite.

### 9.4 Query Handling Model

```text
User query
   |
   +-- Advisory / opinion / recommendation? --> Refuse + educational link
   |
   +-- Performance / returns? --> Official factsheet link only
   |
   +-- Factual scheme or process question? --> Retrieve from official corpus
                                              --> Answer in <= 3 sentences
                                              --> One citation + last-updated footer
```

### 9.5 Compliance Priorities

The problem statement ranks these qualities above conversational intelligence:

1. Accuracy of retrieved facts
2. Facts-only language
3. Valid, consistent citations
4. Correct refusal of advisory queries
5. Privacy: no collection of personal or account identifiers
6. A simple, usable interface

### 9.6 Delivery Checklist

- [ ] One AMC selected and documented
- [ ] Five listed HDFC schemes covered
- [ ] RAG pipeline over official public sources
- [ ] Facts-only answers for the listed query types
- [ ] Max 3 sentences per answer
- [ ] Exactly one citation per answer
- [ ] `Last updated from sources: <date>` footer
- [ ] Refusal path for advisory queries
- [ ] Educational AMFI/SEBI link on refusals
- [ ] Performance queries limited to official factsheet links
- [ ] No PII collection or storage
- [ ] Minimal UI: welcome message, three example questions, disclaimer
- [ ] README with setup, AMC/schemes, RAG architecture, and known limitations
- [ ] Disclaimer: “Facts-only. No investment advice.”
