---
name: "Mutual Fund FAQ Assistant"
description: "Calm, transparent, compliance-first light design system for a facts-only Indian mutual fund FAQ assistant."
---

## Overview

Mutual Fund FAQ Assistant is designed for retail investors checking scheme facts and customer-support teams answering repeat questions. The aesthetic is calm, minimal, and authoritative—resembling a modern, trustworthy Indian fintech utility where accuracy and source transparency take precedence over conversational personality. Generous white space, crisp 1px borders, soft neutral grounds, and restrained teal accents keep focus on the question input, official source citations, and clear compliance boundaries.

## Colors

The palette pairs a soft cool-neutral canvas (`#F7F9FC`) and pure white card surfaces (`#FFFFFF`) with deep navy-charcoal typography (`#1B2430`) and a restrained teal accent (`#00B386`) reserved for primary actions, focus states, and interactive highlights. Five distinct semantic status tints communicate answer classifications without ambiguity.

- **Primary (`#00B386`):** Used sparingly for the Ask button, focus rings, and key interactive accents, paired with deep teal-black (`#002116`) for crisp legibility.
- **Primary Link (`#006C4F`):** Accessible deep teal derived from the primary tonal spread for text links and inline citations on white surfaces.
- **Surface & Ground:** `#F7F9FC` page background with `#FFFFFF` elevated cards and subtle `#E2E8F0` hairline borders.
- **Status Tints:** Semantic background, text, and border triples for factual answers (green), advice refusals (amber), performance redirects (blue), unavailable facts (gray), and personal data warnings (red).

```yaml
colors:
  primary: "#00B386"
  on-primary: "#002116"
  primary-hover: "#009E76"
  primary-link: "#006C4F"
  primary-tint: "#E6F7F2"
  surface-ground: "#F7F9FC"
  surface: "#FFFFFF"
  on-surface: "#1B2430"
  surface-subtle: "#F1F5F9"
  on-surface-muted: "#526071"
  on-surface-subtle: "#627188"
  outline: "#CBD5E1"
  outline-subtle: "#E2E8F0"
  status-factual-bg: "#ECFDF5"
  status-factual-text: "#065F46"
  status-factual-border: "#A7F3D0"
  status-refusal-bg: "#FFFBEB"
  status-refusal-text: "#92400E"
  status-refusal-border: "#FDE68A"
  status-performance-bg: "#EFF6FF"
  status-performance-text: "#1E40AF"
  status-performance-border: "#BFDBFE"
  status-unavailable-bg: "#F3F4F6"
  status-unavailable-text: "#374151"
  status-unavailable-border: "#D1D5DB"
  status-pii-bg: "#FEF2F2"
  status-pii-text: "#991B1B"
  status-pii-border: "#FECACA"
```

## Typography

All interface copy uses **Inter** for clean geometric legibility, clear hierarchy, and crisp numeric rendering. Body copy sits at `16px` with generous `1.625` line height (`26px`) to make compliance disclaimers and factual scheme details effortless to scan.

```yaml
typography:
  headline-lg:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 36px
    letterSpacing: -0.5px
  headline-md:
    fontFamily: "Inter"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: -0.25px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 26px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  label-md:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.1px
```

## Layout & Spacing

Desktop-first single-column layout centered within a `760px` maximum content width, adapting fluidly to mobile viewports with `16px` horizontal padding. A consistent `4px` / `8px` spacing scale governs internal card padding (`20px`–`24px`) and vertical section rhythm (`24px`–`32px`), keeping the interface airy and uncluttered.

```yaml
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 20px
  2xl: 24px
  3xl: 32px
  4xl: 48px
```

## Elevation & Depth

Surfaces rely primarily on **low-contrast hairline outlines** (`1px solid #E2E8F0`) against the `#F7F9FC` ground, paired with very light ambient shadows (`0 1px 3px rgba(27, 36, 48, 0.04)`) on primary interactive cards. No heavy drop shadows, no glassmorphism, and no gradient fills.

## Shapes

Cards and primary input containers use soft `12px` to `16px` rounded corners, while buttons, suggestion cards, and status badges use `12px` or full pill radii (`9999px`) for informational chips.

```yaml
rounded:
  sm: 8px
  DEFAULT: 12px
  md: 12px
  lg: 16px
  full: 9999px
```

## Motion & Micro-interaction

Transitions are understated and immediate, limited to background color, border color, and subtle opacity shifts over `150ms` with `ease-out`. Nothing bounces, loops, or animates layout geometry.

```yaml
motion:
  state-change:
    duration: 150ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
```

## Voice & Content Strategy

- **Tone of voice:** Calm, factual, neutral, and transparent. Never chatty, salesy, or advisory.
- **Capitalisation:** Sentence case for headings, buttons, status labels, and helper copy. Proper title case for official HDFC mutual fund scheme names.
- **Compliance & Boundaries:** Never imply investment advice, portfolio tracking, or return predictions. Always surface the single official scheme source link and fixed snapshot timestamp (`27 Dec 2026`).

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
