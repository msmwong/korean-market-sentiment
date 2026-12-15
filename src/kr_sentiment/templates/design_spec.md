# Korean Market Sentiment Monitor (KMSI) — Visual Design Specification ("Seoul Institutional Macro Terminal")

> **Author:** Kiva (Art Design Agent)  
> **Target Consumers:** Agito (Data Visualization Agent — interactive `dashboard.html`) & Institutional Email Dispatches (`email_weekly.html`, `email_alert.html`)  
> **Aesthetic Direction:** *Seoul Institutional Macro Terminal* — executive quantitative equity & macro research precision inspired by **Taegeuk Royal Navy** and **Goryeo Celadon Jade**, delivered across dual **Light ("Seoul Paper" — default)** and **Dark ("Namsan Obsidian")** surfaces. Pure paper-white chart canvases, hairline Swiss-grid dividers, tabular monospace metrics, zero chartjunk, and unmistakable 3-pillar visual identity.

---

## 1. Critical Antigravity CSP & Generative UI Rules (Non-Negotiable)

1. **Single Allowlisted External Dependency Only:**
   - The **ONLY** external script permitted in `dashboard.html` is:
     ```html
     <script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
     ```
   - **ZERO** Google Fonts (`fonts.googleapis.com` / `fonts.gstatic.com`), **ZERO** external charting or icon CDNs (no Chart.js, ECharts, Plotly, D3, ApexCharts, Highcharts, FontAwesome, Lucide CDN).
   - Every time-series chart, Fear & Greed semi-circular gauge, 3-pillar comparative plot, KRX investor flow diverging bar chart, 10-stock breadth sparkline, conditional forward-return bar matrix, backtest NAV/drawdown/exposure stack, methodology diagram, and UI icon MUST be **bespoke inline SVG** or **HTML5 Canvas** rendered in vanilla JavaScript.

2. **Host Semantic CSS Variable Injection Rule (CRITICAL):**
   - When rendered inside Antigravity's artifact iframe, the host automatically injects semantic theme variables on `:root`:
     `--background`, `--content`, `--card`, `--sidebar`, `--card-border`, `--border`, `--foreground`, `--muted-foreground`, `--placeholder`, `--code-foreground`, `--primary`, `--primary-foreground`, `--secondary`, `--secondary-foreground`, `--accent`, `--link`, `--success`, `--warning`, `--error`, `--chart-1` through `--chart-6`.
   - **NEVER declare `:root { --background: ... }` or local color fallbacks in `<style>` CSS.** Doing so overrides Antigravity's injected host theme tokens.
   - **NEVER reference host-internal `var(--vscode-*)` or `var(--app-*)` tokens.**
   - Instead, execute the **JavaScript Theme Bootstrap** (`SEOUL_THEMES`, Section 3) before initial render: check at runtime whether `--background` is already injected by Antigravity; if unset (standalone browser / GitHub Pages / downloaded HTML), apply **Seoul Paper (`light`, default)** or **Namsan Obsidian (`dark`)** via `document.documentElement.style.setProperty(...)`. Always apply KMSI's 3-pillar & series brand tokens (`--kmsi-main`, `--pillar-1`, `--pillar-2`, `--pillar-3`, etc.) so chart identity stays crisp in both environments, and wire both a Light/Dark toggle button and a live `themechange` listener.

3. **Responsive & Mobile-Friendly Discipline (`360px`+):**
   - Never lock top-level wrappers to `h-screen` / `min-h-screen` / `100vh`; allow natural vertical flow for embedded iframes and desktop browsers.
   - Make the 5-tab navigation strip, `Relative Date` pill bar, news filter pills, and wide quantitative tables horizontally scrollable (`overflow-x-auto whitespace-nowrap`) with sticky first columns on viewports `< 640px`.
   - **Hard Typography Floor:** **`12px` (`text-xs`) minimum everywhere** in `dashboard.html` — including SVG `<text>` axis ticks, event milestone tags, legend labels, pills, table headers, and audit footnotes.

---

## 2. Color System & Semantic Token Architecture

### 2.1 Dual-Theme Surface Palette — Light ("Seoul Paper" Default) & Dark ("Namsan Obsidian")

| Semantic Token | Light Mode (`light` — **Default**) | Dark Mode (`dark`) | Role & Usage |
|---|---|---|---|
| `--background` | `#F5F7FA` | `#0A101B` | Page canvas / outer viewport backdrop |
| `--content` | `#F5F7FA` | `#0D1422` | Main content container backdrop |
| `--card` | `#FFFFFF` | `#111A2B` | Primary chart panels, KPI cards, quant tables |
| `--sidebar` | `#EEF2F6` | `#172236` | Table headers (`<thead>`), segmented pill tracks, collapsible stats drawer, filter bars |
| `--card-border` | `#DCE3EC` | `#22304A` | `1px` hairline panel borders, dashed chart gridlines, row separators |
| `--border` | `#C4CFDD` | `#324566` | Interactive pill outlines, buttons, inputs, tooltip frames |
| `--foreground` | `#0B1E36` | `#F1F5F9` | Primary headlines, KPI numerals, table data (Deep Taegeuk Navy Ink in Light) |
| `--muted-foreground` | `#4E5E73` | `#94A3B8` | Axis tick labels, units, captions, metadata, inactive tabs |
| `--primary` | `#0F3557` | `#4A90E2` | **Taegeuk Royal Navy** — active tab underline, active `Relative Date` pill, primary CTA |
| `--primary-foreground` | `#FFFFFF` | `#0A101B` | High-contrast ink directly on `--primary` fills |
| `--secondary` | `#EEF2F6` | `#172236` | Neutral badges, inactive segmented buttons |
| `--accent` | `#E2EAF3` | `#1E2C45` | Table row hover, subtle interactive pill hover |
| `--link` | `#0F3557` | `#60A5FA` | External RSS headline links, disclosure triggers, GitHub/data links |
| `--success` | `#15803D` | `#22C55E` | Positive returns, Risk-On bullish regime, net buying inflows, high hit rate |
| `--warning` | `#B45309` | `#F59E0B` | Caution / stretched euphoria, defensive risk-off warning, transition alerts |
| `--error` | `#B91C1C` | `#EF4444` | Negative returns, Extreme Fear / Capitulation, net selling outflows, critical alerts |

> **International Sign Convention Notice (Important for Korea Coverage):** Domestic Korean retail trading apps (HTS/MTS) traditionally use red for gains and blue for losses. KMSI strictly follows the **International Institutional Standard** (`--success` Green = Positive / Bullish / Net Buy; `--error` Red = Negative / Bearish / Net Sell), always paired with explicit `+` / `-` signs and `▲` / `▼` directional glyphs to prevent any Seoul-vs-Global misreading.

### 2.2 Headline KMSI & 3-Pillar Korean Institutional Brand Palette

Selected for maximum chromatic separation across all 3 pillars with **zero visual collision against red/green PnL** and full deuteranopia/protanopia distinguishability:

| Series / Pillar | Weight | Custom Token | Chart Token | Light (`light`) | Dark (`dark`) | Visual Character & Role |
|---|---:|---|---|---|---|---|
| **Headline KMSI Composite** | 100% | `--kmsi-main` | `--chart-1` | `#0F3557` | `#4A90E2` | **Taegeuk Royal Navy / Luminous Cerulean** — flagship `2.4px` composite curve |
| **Pillar 1: Market Internals & Cross-Asset** | 45% | `--pillar-1` | `--chart-2` | `#1D4ED8` | `#60A5FA` | **Han River Cobalt** — KOSPI/KOSDAQ trend, Semis, breadth, vol, FX, KTB/EM credit |
| **Pillar 2: Retail ("Donghak Ants") & Macro** | 35% | `--pillar-2` | `--chart-3` | `#D97706` | `#F59E0B` | **Joseon Amber-Gold** — KODEX Lev/Inv-2X ("곱버스"), EWY flows, BOK CCSI/BSI, Exports |
| **Pillar 3: Search Attention & News Pulse** | 20% | `--pillar-3` | `--chart-4` | `#0D9488` | `#2DD4BF` | **Goryeo Celadon Teal** — Korean/Global Wikipedia FOMO vs. Fear & Bilingual RSS news |

### 2.3 Auxiliary Series & KRX Investor Flow Tokens

| Series / Role | Token | Light (`light`) | Dark (`dark`) | Usage |
|---|---|---|---|---|
| **KOSPI Benchmark / Reference** | `--series-kospi` | `#475569` | `#94A3B8` | Secondary price overlay (`1.6px` dashed or subtle grey benchmark line in backtest) |
| **KOSDAQ / Korea Semis Basket** | `--series-semi` / `--chart-5` | `#7C3AED` | `#A78BFA` | Samsung + SK Hynix semi bellwether & KOSDAQ comparative overlay |
| **USD/KRW FX Stress** | `--series-fx` / `--chart-6` | `#BE123C` | `#FB7185` | Secondary-axis FX stress & realized volatility curves |
| **KRX Retail ("Donghak Ants")** | `--flow-retail` | `#D97706` | `#F59E0B` | Matches Pillar 2 Amber-Gold for instant mental continuity |
| **KRX Foreign Investors** | `--flow-foreign` | `#1D4ED8` | `#60A5FA` | Cobalt — offshore institutional flow bar/line |
| **KRX Domestic Institutions** | `--flow-inst` | `#0D9488` | `#2DD4BF` | Celadon Teal — pension/trust/financial investment flow |
| **Zero / Neutral Anchor Line** | `--zero-line` | `#94A3B8` | `#475569` | Crisp `1.5px` solid `y = 0` or `CCSI/BSI = 100` anchor |

### 2.4 Five Sentiment Regimes & `regime_tone` Badge Contract

Synced identically across `SPEC.md`, Kuuga's `dashboard_payload.json`, Agito's `dashboard.html`, and Kiva's email templates:

| `kmsi_score` Range | `kmsi_index` | `regime_label` | `regime_tone` | Semantic Token | Prefix Glyph | Gauge Arc Color (Light / Dark) |
|---|---|---|---|---|---|---|
| `>= +1.50σ` | `88–100` | `Extreme Greed / Euphoria` | `caution` | `--warning` | `◆` | `#D97706` / `#F59E0B` |
| `+0.75σ to +1.50σ` | `73–88` | `Optimistic / Risk-On` | `bullish` | `--success` | `▲` | `#15803D` / `#22C55E` |
| `-0.75σ to +0.75σ` | `27–73` | `Neutral / Balanced` | `neutral` | `--muted-foreground` | `●` | `#64748B` / `#94A3B8` |
| `-1.50σ to -0.75σ` | `12–27` | `Cautious / Risk-Off` | `caution` | `--warning` | `◆` | `#EA580C` / `#FB923C` |
| `<= -1.50σ` | `0–12` | `Extreme Fear / Capitulation` | `bearish` | `--error` | `▼` | `#B91C1C` / `#EF4444` |

**Badge Styling Formula (Adaptive Across Light, Dark & Host-Injected Themes):**
- Background: `color-mix(in srgb, var(--token) 13%, transparent)`
- Border: `1px solid color-mix(in srgb, var(--token) 38%, transparent)`
- Ink: `var(--token)` with `font-weight: 700; font-size: 12px; letter-spacing: 0.02em;`

### 2.5 Accessibility & WCAG AA / AAA Contrast Guardrails

- **Primary Ink Contrast:** `#0B1E36` on `#FFFFFF` = **`16.6:1`** (WCAG AAA); `#F1F5F9` on `#111A2B` = **`15.4:1`** (WCAG AAA).
- **Muted Ink Contrast:** `#4E5E73` on `#FFFFFF` = **`6.6:1`** (WCAG AA+); `#94A3B8` on `#111A2B` = **`6.5:1`** (WCAG AA+).
- **Semantic Ink Contrast on White Card:** `--primary` `#0F3557` (`12.6:1`), `--success` `#15803D` (`5.1:1`), `--warning` `#B45309` (`5.0:1`), `--error` `#B91C1C` (`6.5:1`) — all pass WCAG AA (`>= 4.5:1`) for normal text.
- **Pillar Stroke vs. Text Rule:** In Light Mode, Pillar 2 stroke `#D97706` (`3.2:1` on white) and Pillar 3 stroke `#0D9488` (`3.7:1` on white) excel as chart curves, progress bars, and `10px × 10px` color swatches (`>= 3:1` non-text UI contrast), but **never render `#D97706` as small body text on `#FFFFFF`**. Always pair pillar swatches with `--foreground` (`#0B1E36`) text labels or use `#B45309` / `#0F766E` for tinted text badges.
- **Color-Blind Redundancy:** Every directional metric pairs color with signed prefixes (`+` / `-`), arrows (`▲` / `▼`), or explicit text (`Net Buy` / `Net Sell`, `Above 50DMA` / `Below 50DMA`).

---

## 3. Standalone vs. Antigravity Theme Bootstrap (Drop-In JS)

**CRITICAL:** Never declare `:root { --background: ... }` in `<style>` CSS. Execute this exact bootstrap at the top of `<script>` prior to rendering any SVG or Canvas charts:

```js
const SEOUL_THEMES = {
  light: {
    "--background": "#F5F7FA",
    "--content": "#F5F7FA",
    "--card": "#FFFFFF",
    "--sidebar": "#EEF2F6",
    "--card-border": "#DCE3EC",
    "--border": "#C4CFDD",
    "--foreground": "#0B1E36",
    "--muted-foreground": "#4E5E73",
    "--primary": "#0F3557",
    "--primary-foreground": "#FFFFFF",
    "--secondary": "#EEF2F6",
    "--accent": "#E2EAF3",
    "--link": "#0F3557",
    "--success": "#15803D",
    "--warning": "#B45309",
    "--error": "#B91C1C",
    "--chart-1": "#0F3557",
    "--chart-2": "#1D4ED8",
    "--chart-3": "#D97706",
    "--chart-4": "#0D9488",
    "--chart-5": "#7C3AED",
    "--chart-6": "#BE123C",
  },
  dark: {
    "--background": "#0A101B",
    "--content": "#0D1422",
    "--card": "#111A2B",
    "--sidebar": "#172236",
    "--card-border": "#22304A",
    "--border": "#324566",
    "--foreground": "#F1F5F9",
    "--muted-foreground": "#94A3B8",
    "--primary": "#4A90E2",
    "--primary-foreground": "#0A101B",
    "--secondary": "#172236",
    "--accent": "#1E2C45",
    "--link": "#60A5FA",
    "--success": "#22C55E",
    "--warning": "#F59E0B",
    "--error": "#EF4444",
    "--chart-1": "#4A90E2",
    "--chart-2": "#60A5FA",
    "--chart-3": "#F59E0B",
    "--chart-4": "#2DD4BF",
    "--chart-5": "#A78BFA",
    "--chart-6": "#FB7185",
  },
};

const KMSI_BRAND_TOKENS = {
  light: {
    "--kmsi-main": "#0F3557",
    "--pillar-1": "#1D4ED8",
    "--pillar-2": "#D97706",
    "--pillar-3": "#0D9488",
    "--series-kospi": "#475569",
    "--series-semi": "#7C3AED",
    "--series-fx": "#BE123C",
    "--flow-retail": "#D97706",
    "--flow-foreign": "#1D4ED8",
    "--flow-inst": "#0D9488",
    "--zero-line": "#94A3B8",
    "--band-greed": "rgba(217, 119, 6, 0.08)",
    "--band-fear": "rgba(185, 28, 28, 0.08)",
  },
  dark: {
    "--kmsi-main": "#4A90E2",
    "--pillar-1": "#60A5FA",
    "--pillar-2": "#F59E0B",
    "--pillar-3": "#2DD4BF",
    "--series-kospi": "#94A3B8",
    "--series-semi": "#A78BFA",
    "--series-fx": "#FB7185",
    "--flow-retail": "#F59E0B",
    "--flow-foreign": "#60A5FA",
    "--flow-inst": "#2DD4BF",
    "--zero-line": "#475569",
    "--band-greed": "rgba(245, 158, 11, 0.11)",
    "--band-fear": "rgba(239, 68, 68, 0.11)",
  },
};

function applyKmsiBrandTokens(mode) {
  const tokens = KMSI_BRAND_TOKENS[mode] || KMSI_BRAND_TOKENS.light;
  const root = document.documentElement;
  for (const [k, v] of Object.entries(tokens)) {
    root.style.setProperty(k, v);
  }
}

function applySeoulTheme(mode) {
  const resolved = mode === "dark" ? "dark" : "light";
  const palette = SEOUL_THEMES[resolved];
  const root = document.documentElement;
  for (const [k, v] of Object.entries(palette)) {
    root.style.setProperty(k, v);
  }
  applyKmsiBrandTokens(resolved);
  root.dataset.theme = resolved;
  root.classList.toggle("dark", resolved === "dark");
  root.classList.toggle("light", resolved === "light");
  try { localStorage.setItem("kmsi_theme", resolved); } catch (_) {}
  window.dispatchEvent(new CustomEvent("seoul-theme-change", { detail: { mode: resolved } }));
}

function detectLuminanceMode(bgValue) {
  if (!bgValue) return "light";
  const v = bgValue.trim().toLowerCase();
  if (document.documentElement.classList.contains("light")) return "light";
  if (document.documentElement.classList.contains("dark")) return "dark";
  const hex = v.match(/^#([0-9a-f]{6})$/);
  if (hex) {
    const r = parseInt(hex[1].slice(0, 2), 16);
    const g = parseInt(hex[1].slice(2, 4), 16);
    const b = parseInt(hex[1].slice(4, 6), 16);
    return (0.299 * r + 0.587 * g + 0.114 * b) >= 140 ? "light" : "dark";
  }
  const rgb = v.match(/rgba?\(\s*(\d+),\s*(\d+),\s*(\d+)/);
  if (rgb) {
    return (0.299 * +rgb[1] + 0.587 * +rgb[2] + 0.114 * +rgb[3]) >= 140 ? "light" : "dark";
  }
  return "light";
}

function initSeoulTheme() {
  const root = document.documentElement;
  const hostBg = getComputedStyle(root).getPropertyValue("--background").trim();
  if (hostBg) {
    // Antigravity host injected semantic surfaces — respect host theme, apply KMSI pillar tokens
    root.dataset.hostInjected = "true";
    const mode = detectLuminanceMode(hostBg);
    root.dataset.theme = mode;
    applyKmsiBrandTokens(mode);
    window.addEventListener("themechange", () => {
      const updatedBg = getComputedStyle(root).getPropertyValue("--background").trim();
      const nextMode = detectLuminanceMode(updatedBg);
      root.dataset.theme = nextMode;
      applyKmsiBrandTokens(nextMode);
      window.dispatchEvent(new CustomEvent("seoul-theme-change", { detail: { mode: nextMode } }));
    });
    return;
  }
  // Standalone browser / GitHub Pages — default to Seoul Paper Light
  let saved = null;
  try { saved = localStorage.getItem("kmsi_theme"); } catch (_) {}
  applySeoulTheme(saved === "dark" ? "dark" : "light");
}

function toggleSeoulTheme() {
  const current = document.documentElement.dataset.theme || "light";
  applySeoulTheme(current === "dark" ? "light" : "dark");
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
```

> **Live Chart Repaint Rule:** Subscribe `window.addEventListener("seoul-theme-change", renderActiveTabCharts)` so every SVG and Canvas visual repaints strokes, regime zone fills, zero-lines, gridlines, and tooltip tokens instantly without resetting the active tab, timeframe pill, or news filter.

---

## 4. Typography System (Zero External Fonts, Bilingual KR/EN Ready)

Includes native Korean CJK system font fallbacks (`Apple SD Gothic Neo`, `Malgun Gothic`) so Korean RSS headlines, KRX stock names, and Wikipedia cluster terms render cleanly alongside crisp institutional Latin typography and tabular monospace quant numbers:

| Role | Font Stack | Size / Line-Height | Weight & Tracking |
|---|---|---|---|
| **Masthead Title (`h1`)** | `-apple-system, BlinkMacSystemFont, "Segoe UI", "Apple SD Gothic Neo", "Malgun Gothic", Roboto, "Helvetica Neue", Arial, sans-serif` | `22px`–`26px` / `1.2` (`text-xl`–`text-2xl`) | `700`, `-0.02em` |
| **Section / Chart Heading (`h2`)** | Same sans + CJK stack | `16px`–`18px` / `1.3` (`text-base`–`text-lg`) | `700`, `-0.015em` |
| **Card / Sub-panel Heading (`h3`)** | Same sans + CJK stack | `14px` / `1.35` (`text-sm`) | `600`, `0` |
| **Desk Eyebrow / Kicker** | Same sans + CJK stack | `12px` / `1.2` (`text-xs`) | `700`, `uppercase`, `+0.08em` |
| **Body / Contrarian Narrative / News** | Same sans + CJK stack | `13px`–`14px` / `1.55` | `400`–`500` |
| **KPI Hero Numeral** | `ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace` | `26px`–`32px` / `1.1` | `700`, `font-variant-numeric: tabular-nums` |
| **Quant Tables, Axis Ticks, Badges** | Same monospace stack | `12px`–`13px` / `1.35` (`text-xs`) | `500`–`600`, `font-variant-numeric: tabular-nums` |

**Hard Floor:** Never render any font smaller than `12px` (`text-xs`) anywhere in `dashboard.html` — including SVG axis ticks, event callout tags, legend items, pills, and data-audit footnotes.

---

## 5. Layout Grid, Chrome & Interactive Controls

### 5.1 Architectural Spacing & Surface Hierarchy

- **Max Content Width:** `1380px` centered (`max-w-[1380px] mx-auto px-4 sm:px-6 lg:px-8 py-5`).
- **Surface Elevation:** Flat Swiss-grid precision — separate surfaces using `1px solid var(--card-border)` hairlines and subtle `--background` → `--card` → `--sidebar` luminance steps rather than heavy drop shadows.
- **Border Radius:** Primary chart & table cards `8px` (`rounded-lg`), inner KPI tiles `6px` (`rounded-md`), segmented `Relative Date` pills `5px`, regime/status badges `4px`–`9999px`.
- **Spacing Rhythm:** `20px`–`24px` (`space-y-5` / `space-y-6`) vertical rhythm between major blocks; `16px` (`gap-4`) grid gutters; `20px` (`p-5`) card padding (`p-4` on `< 640px`).

### 5.2 Top Masthead & 5-Tab Navigation Bar

- **Masthead Bar:**
  - **Left:** Subtle uppercase desk kicker (`SEOUL MACRO QUANT · KOREA MULTI-PILLAR SENTIMENT`), bold title **`Korean Market Sentiment Monitor (KMSI)`**, and compact metadata strip (`As-Of: YYYY-MM-DD`, `3 Pillars · 16 Causal Components`, `KOSPI Calendar`, `Zero-Look-Ahead Verified` badge).
  - **Right:** Live **Regime Pill** (colored by `regime_tone`), **Light / Dark Theme Toggle** (`☀ Seoul Paper` / `☾ Namsan Obsidian`), and optional JSON snapshot export trigger.
- **5-Tab Strip (Directly Below Masthead):**
  - Horizontally scrollable on narrow screens (`overflow-x-auto whitespace-nowrap flex gap-1 border-b border-[var(--card-border)]`).
  - Active tab: `2px` solid bottom rule in `var(--primary)`, `font-weight: 700`, `color: var(--foreground)`.
  - Inactive tab: `color: var(--muted-foreground)`, hover `color: var(--foreground)` with subtle `--accent` background.
  - **Exact 5 Tabs:**
    1. `Headline KMSI & 3-Pillar Overview`
    2. `Market Internals & 10-Stock Breadth`
    3. `Donghak Ants Retail Flows & Macro`
    4. `Search Attention & Bilingual News`
    5. `Contrarian Regimes, Backtest & Audit`

### 5.3 `Relative Date` Pill Bar & Collapsible Statistics Drawer

- **Presets (in order):** `1M` | `3M` | `6M` | `YTD` | `1Y` | `2Y` | `5Y` | `ALL` (Default: `5Y`).
- **Outer Track:** `bg-[var(--sidebar)] border border-[var(--card-border)] rounded-md p-0.5 inline-flex items-center gap-0.5 overflow-x-auto max-w-full`.
- **Active Pill:** `bg-[var(--primary)] text-[var(--primary-foreground)] font-semibold px-2.5 py-1 rounded text-xs font-mono tabular-nums`.
- **Inactive Pill:** `text-[var(--muted-foreground)] hover:text-[var(--foreground)] hover:bg-[var(--accent)] px-2.5 py-1 rounded text-xs font-mono tabular-nums`.
- **`Show / Hide Statistics` Collapsible Panel:** Right-aligned button (`⊞ Show Statistics` / `⊟ Hide Statistics`) expanding a `--sidebar` summary table recomputed dynamically over the active date slice:
  `Series` (with `10px` swatch) | `Latest` | `1W Δ` | `1M Δ` | `Min` | `Max` | `Mean` | `Std Dev` | `5Y Pct`.

---

## 6. Explicit SVG / Canvas Chart Styling Rules for Agito

1. **Zero & Neutral Reference Anchors:**
   - Render `y = 0` (for all z-score and flow charts) and `y = 100` (for BOK CCSI/BSI) as a crisp **solid** horizontal line: `stroke: var(--zero-line)`, `stroke-width="1.5"`.
2. **Horizontal Gridlines & Extreme Regime Bands:**
   - Horizontal gridlines only: `stroke: var(--card-border)`, `stroke-width="1"`, `stroke-dasharray="3 3"`. Omit vertical gridlines except for explicit historical Korean macro event markers and the backtest IS/OOS `split_date`.
   - On Headline KMSI time-series charts, shade `y >= +1.50σ` with `var(--band-greed)` and `y <= -1.50σ` with `var(--band-fear)`, bounded by subtle dashed threshold guides (`stroke-dasharray="4 4"`, `stroke: var(--border)`) and right-edge `12px` monospace tags (`+1.5σ`, `-1.5σ`).
3. **Korean Macro Event Annotations (`events[]`):**
   - Draw `1px` vertical dashed markers (`stroke: var(--border)`, `stroke-dasharray="3 3"`) for events falling within the active `Relative Date` window (e.g., *COVID Crash & Donghak Ant Surge*, *KOSPI 3,305 Peak*, *Legoland Credit Shock*, *KRX Short-Selling Ban*, *Value-Up Program*, *Martial Law FX Shock*, *Short-Selling Resumption*).
   - Render a clean top dot/pill marker (`r="3.5"`, `fill: var(--primary)`) or staggered top label so event text NEVER collides on zoomed-out `ALL` windows; surface the exact event label inside the hover tooltip whenever the crosshair is within `±10` trading days of an event date.
4. **Fear & Greed Semi-Circular Gauge (`0–100` SVG):**
   - `180°` arc split into 5 contiguous regime segments proportional to `SPEC.md` cutoffs: `0–12` (Extreme Fear `#B91C1C` / `#EF4444`), `12–27` (Cautious `#EA580C` / `#FB923C`), `27–73` (Neutral `#64748B` / `#94A3B8`), `73–88` (Optimistic `#15803D` / `#22C55E`), `88–100` (Extreme Greed `#D97706` / `#F59E0B`).
   - Crisp tapered indicator needle pointing to `kmsi_index`, anchored by a central pivot circle, with `kmsi_index` (`26px` bold monospace) and `regime_label` centered cleanly below the pivot.
5. **Series Line Weights & Interactive Legends:**
   - Headline KMSI: `2.4px` solid (`var(--kmsi-main)`) with soft vertical gradient fill fading from `12%` opacity down to `0%` at `y = 0`.
   - Pillar & component curves: `2.0px` solid (`stroke-linejoin="round"`, `stroke-linecap="round"`).
   - Benchmark overlays (`KOSPI` / `Buy & Hold`): `1.7px` dashed (`stroke-dasharray="5 3"`) in `var(--series-kospi)`.
   - Hovering any legend chip elevates that curve (`stroke-width: 2.8px`) and dims sibling curves (`opacity: 0.25`); clicking toggles visibility and rescales the Y-axis smoothly.
6. **Interactive Hover Crosshair & Frosted Glass Tooltip:**
   - Mouse/touch hover draws a vertical crosshair (`1px`, `stroke-dasharray="3 3"`, `stroke: var(--muted-foreground)`) and snaps active dots (`r="4"`, `stroke: var(--card)`, `stroke-width="1.5"`) across all synchronized panels simultaneously.
   - Floating glass tooltip:
     - `background: color-mix(in srgb, var(--card) 94%, transparent)`
     - `backdrop-filter: blur(8px)`
     - `border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; min-width: 220px;`
     - Header: `YYYY-MM-DD` (`12px` bold monospace) + optional Korean event badge if near a milestone date.
     - Rows: `10px` color swatch + series name + right-aligned tabular monospace value.
     - **Viewport Clamping:** Automatically flip tooltip left of cursor when `mouseX > chartWidth * 0.62`.

---

## 7. Detailed 5-Tab Layout Blueprint

### Tab 1: Headline KMSI & 3-Pillar Overview

- **Top Executive KPI Strip (`grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4`):**
  1. **Headline KMSI (`σ`)**: Large tabular `kmsi_score` (`+0.42σ`), signed `kmsi_wow_delta` & `kmsi_mom_delta`, and `regime_label` tone badge.
  2. **Fear & Greed Index (`0–100`)**: Compact inline semi-circular SVG gauge showing `kmsi_index` (`63.1 / 100`) across the 5 regime arcs.
  3. **Historical Percentile**: `kmsi_percentile_5y` (`5Y`) and `kmsi_percentile_all` (`All-Time`) with a `0–100%` horizontal quantile bar and marker tick.
  4. **Sentiment Momentum (`21D RoC Z`)**: Signed `kmsi_momentum` (`+0.31σ`) with directional arrow (`Accelerating` / `Rolling Over` / `Stable`).
- **Hero Synchronized 2-Panel SVG Chart (Full-Width Card):**
  - Toolbar: `Relative Date` pill bar (`1M`–`ALL`, default `5Y`), optional `Overlay KOSPI` toggle, `Event Markers` toggle, and `Show / Hide Statistics` drawer button.
  - **Top Panel (68% height):** Headline KMSI (`--kmsi-main`, `2.4px`), `±1.5σ` extreme bands, solid `0.0` anchor, historical Korea event markers, optional secondary-axis KOSPI line.
  - **Bottom Panel (32% height):** KMSI Momentum diverging histogram bars (`--success` positive / `--error` negative at `70%` opacity) sharing the exact hover crosshair date.
- **3-Pillar Telemetry Row (`grid-cols-1 lg:grid-cols-3 gap-4`):**
  - One card per pillar (`pillar_market_internals` 45% `--pillar-1`, `pillar_retail_macro` 35% `--pillar-2`, `pillar_search_news` 20% `--pillar-3`) with `3px` top brand border, weight pill, score (`σ`), `1W Δ`, `5Y Percentile` mini-bar, and `tone` badge.
- **3-Pillar Comparative Multi-Line SVG Chart + Contrarian Narrative Banner:**
  - Interactive 3-line SVG comparing P1 (`--pillar-1`), P2 (`--pillar-2`), and P3 (`--pillar-3`) over the selected `Relative Date` window to spot divergences (e.g., Retail Euphoria vs. Market Internals stress).
  - Full-width **Contrarian Desk Assessment** card (`4px` left `--primary` accent border) displaying `contrarian_summary`.

### Tab 2: Market Internals & 10-Stock Breadth

- **Korea Cross-Asset Snapshot Strip (`grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3`):**
  - Compact cards for `KOSPI` (`kospi_close`, `1D` / `1M` / `YTD`), `KOSDAQ` (`kosdaq_close`, `1D` / `1M`), `USD/KRW` (`usdkrw`, `1M`), `EWY (USD)` (`ewy_close`, `1M`), `KOSPI 20D Vol` (`kospi_vol_20d` & `VIX`), and `KTB 10Y / 3Y` (`ktb_10y`, `ktb_3y`, `ktb_spread_bps`).
- **2-Column Market Internals Chart Grid (`grid-cols-1 lg:grid-cols-2 gap-4`):**
  - **Left:** KOSPI vs. Korea Semis Bellwether (`semi_basket`) & KOSDAQ Normalized Performance SVG (indexed to `100` at start of selected `Relative Date` window).
  - **Right:** FX & Volatility Stress SVG (`usdkrw` in `--series-fx` on left axis + `kospi_vol_20d` area/line on right axis).
- **10 Liquid KRX Leaders Breadth Panel (`breadth_stocks[]`):**
  - Header bar showing Breadth Ratio (`X / 10 Above 50D SMA` + percentage bar).
  - Sortable quantitative table (sticky `Stock` column on mobile): `Ticker & Name` | `Sector` | `Close (KRW)` | `1D %` | `21D %` | `63D %` | `vs 50D SMA` (inline diverging mini-bar + `Above`/`Below` badge) | `63D Trend` (inline SVG sparkline).
- **Pillar 1 Component Breakdown Table (7 Components):**
  - Filtered slice of `components[]` where `pillar == "pillar_market_internals"` showing `Latest Z`, `1W Δ`, `5Y Pct`, `63D Sparkline`, and `Source`.

### Tab 3: Donghak Ants Retail Flows & Macro Surveys

- **Live KRX Investor Net Buying Panel (`krx_live_flows`):**
  - Header with live `bizdate` badge and units (`KRW Billion / 십억원`).
  - Side-by-side **KOSPI** & **KOSDAQ** horizontal diverging bar cards showing **Retail ("Donghak Ants", `--flow-retail`)**, **Foreign (`--flow-foreign`)**, and **Institutional (`--flow-inst`)** net flows with explicit signed figures (`+1,177.6 bn` / `-1,748.7 bn`).
  - If `krx_live_flows.history` has `>= 2` sessions, render a stacked/grouped daily net-flow bar SVG below.
- **ETF Leverage vs. Inverse ("곱버스") & Offshore Flow SVG Chart (Full-Width):**
  - Interactive 3-line z-score chart over `Relative Date` window: `KODEX Lev / Inv-2X` (`kodex_lev_inv_z`, `--pillar-2`), `KOSDAQ150 Lev / Inv` (`kosdaq_lev_inv_z`, `--series-semi`), and `EWY Offshore Flow` (`ewy_flow_z`, `--pillar-1`).
- **2-Column Korea Macro Surveys & Trade Panel (`grid-cols-1 lg:grid-cols-2 gap-4`):**
  - **Left:** **BOK Consumer (CCSI) & Business (BSI) Sentiment SVG** (`bok_ccsi` in `--kmsi-main`, `bok_bsi` in `--pillar-3`) with crisp solid `100.0` neutral expansion/contraction threshold line and `+30d causal publication lag` pill.
  - **Right:** **Korea Exports YoY Growth SVG** (`exports_yoy` diverging bar/area chart around `0%`) with `+35d causal publication lag` pill and latest reading badge.

### Tab 4: Search Attention & Bilingual News Pulse

- **Live Bilingual News Pulse Hero Split (`grid-cols-1 lg:grid-cols-12 gap-4`):**
  - **Left (5 cols) — News Sentiment Gauge & Mix Card:** `sentiment_index_100` (`0–100`), `sentiment_label` badge, KR vs. EN headline counts (`kr_count` / `en_count`), 3-segment proportional polarity bar (`bullish_pct` Green / `neutral_pct` Slate / `bearish_pct` Red), and `top_keywords` interactive tag strip.
  - **Right (7 cols) — Wikipedia Retail & Global Attention SVG Chart:** Multi-line z-score chart comparing `KO Wiki FOMO vs. Fear Polarity` (`wiki_fomo_fear_z`, `--pillar-3`), `KO Retail Attention Heat` (`wiki_attention_heat_z`, `--pillar-2`), and `Global EN Korea Attention` (`global_attention_z`, `--pillar-1`).
- **Live Bilingual Financial News Feed (`news_pulse.headlines[]`):**
  - Interactive filter bar: `All` | `Korean (KR)` | `English (EN)` | `Bullish` | `Neutral` | `Bearish` + live keyword search box.
  - Scannable institutional feed rows: Language pill (`KR` / `EN`), sentiment tone pill + signed score (`+0.65`), bold clickable title (`target="_blank" rel="noopener noreferrer"`), source & timestamp metadata, and `matched_terms` lexicon chips (supporting Korean & English terms).

### Tab 5: Contrarian Regimes, Backtest & Data Audit

- **Conditional Forward-Return Regime Study (`regime_study`):**
  - Asset toggle pills: `KOSPI` | `KOSDAQ` | `EWY` | `Semis` + Horizon toggle pills: `1M (21d)` | `3M (63d)` | `6M (126d)`.
  - **Paired Layout:** Grouped diverging bar SVG showing Mean Forward Return across the 5 KMSI buckets (highlighting the currently active bucket with a `2px` `--primary` outline) alongside the complete Regime Matrix table (`Bucket` | `Obs (n)` | `Mean Ret` | `Median Ret` | `Hit Rate` with inline bar | `Avg Max DD`).
- **Tactical KOSPI Overlay Backtest (`backtest`, `5 bps` TC, `T+1` Lag):**
  - **Synchronized 3-Tier SVG Stack:**
    1. **Cumulative Equity Curve (55%):** Tactical KMSI Overlay (`--kmsi-main`, `2.2px` solid) vs. KOSPI Buy & Hold (`--series-kospi`, `1.7px` dashed), with vertical dashed `split_date` divider labeling `70% In-Sample` | `30% Out-of-Sample`.
    2. **Underwater Drawdown (25%):** Shaded Strategy DD vs. Benchmark DD.
    3. **Dynamic Portfolio Exposure Weight (20%):** Stepped area plot (`0.40x` to `1.25x`) in `--pillar-3` showing contrarian overweighting in Extreme Fear and defensive trimming in stress/euphoria.
  - **Performance Comparison Table:** Side-by-side tabs or columns for **Full Sample**, **70% IS**, and **30% OOS**: `CAGR`, `Ann Vol`, `Sharpe`, `Max Drawdown`, `Calmar`, `Annual Turnover`.
- **Strictly Causal Methodology & Live Data Audit (`audit`):**
  - **Zero-Look-Ahead Verification Banner:** Green `--success` pass badge displaying `causality_max_diff` (`<= 1e-12`) and end-truncation invariance confirmation.
  - **4-Stage Causal Pipeline Diagram (Inline SVG):** `16 Free Public Feeds + Lag Shift` → `Causal 252D Rolling Z-Scores (Clipped ±3σ)` → `Weighted 3-Pillar Composite (45/35/20)` → `KMSI Score (σ), 0–100 Index & T+1 Tactical Signals`.
  - **16-Component Coverage & Feed Audit Table** (`components[]` + `audit.sources[]`): `Component / Feed`, `Pillar`, `Source`, `Causal Lag`, `Last Date`, `Status` (`LIVE` / `STALE` / `LAGGED`).
  - **Alert History Log (`audit.alert_history[]`):** Reverse-chronological table of SHA-256 deduplicated alerts triggered.

---

## 8. Number Formatting & Null-Safety Conventions

| Metric Type | Format Pattern | Example |
|---|---|---|
| KMSI Score / Pillar Score / Momentum | Signed 2 decimals + `σ` | `+0.42σ`, `-1.68σ` |
| Fear & Greed / News Index (`0–100`) | 1 decimal (or integer in compact badges) | `63.1`, `18.4` |
| WoW / MoM Score Changes | Signed 2 decimals | `+0.18`, `-0.25` |
| Percentiles (`5Y`, `All-Time`) | Rounded integer ordinal | `64th`, `91st`, `12th` |
| Index Levels (`KOSPI`, `KOSDAQ`, `USD/KRW`) | Comma-grouped, 1–2 decimals | `2,512.4`, `1,430.5` |
| KRX Net Flows (`personal/foreign/inst`) | Signed comma-grouped, 1 decimal + `bn` | `+1,177.6 bn`, `-1,748.7 bn` |
| Percentage Returns / Exports / Vol / Yields | Signed 1–2 decimals + `%` (unsigned for Vol/Yield) | `+2.1%`, `16.5%`, `3.65%` |
| KTB 10Y–3Y Spread | Signed/unsigned 1 decimal + `bps` | `+9.7 bps` |
| Missing / Unavailable Values | Em-dash (`—`), never `NaN`, `null`, or `undefined` | `—` |
