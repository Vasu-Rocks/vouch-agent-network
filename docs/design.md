# UI and UX Brief

## Direction

A calm control room: a person should see within five seconds who is active, what is happening and whether anything is wrong.

- **Home is for everyone.** Everyday words, one column, larger text (17px) and one main button for each card. No IDs, skill names or action names.
- Technical detail stays one click away, on the other tabs.
- Text and tables first. No decorative charts, robots or glowing "AI" effects.
- Every score can be opened to show how it was earned.
- The stop button is always visible.

## Colour

Light theme only for the MVP, so there is one version to get right.

| Name | Hex | Use |
|---|---|---|
| Paper | `#F7F8F6` | Page background |
| Surface | `#FFFFFF` | Tables and panels |
| Ink | `#1B2421` | Main text |
| Muted | `#5A6662` | Secondary text |
| Line | `#D9DFDB` | Borders |
| Pine | `#1F6B52` | Main buttons, links, verified |
| Amber | `#8A5A00` | Waiting for a person, paused |
| Red | `#B3261E` | Stop, failed, blocked attack |

Colour never carries meaning alone. A status always has a word too.

## Typography

System fonts, so the page works offline.

- Text: `system-ui, "Segoe UI", sans-serif`
- IDs, hashes and signatures: `ui-monospace, Consolas, monospace`

| Use | Size | Weight |
|---|---|---|
| Page title | 24px | 600 |
| Section title | 18px | 600 |
| Body and tables | 15px | 400 |
| Small labels | 13px | 400 |

Numbers in tables use equal-width digits (`font-variant-numeric: tabular-nums`).

## Layout

- Maximum width 1120px, with 24px side padding.
- Spacing steps: 4, 8, 16, 24, 40px.
- Corners 6px. Thin borders instead of shadows.
- Detail opens beside the list on wide screens and below it under 800px.

## Components

| Component | Rule |
|---|---|
| Trust score | Number plus a thin bar, such as `51.5` |
| Trust receipt | Signed change, reason, job link, resulting score |
| Status | Word with a small coloured dot |
| ID | First 8 characters, with the full ID on selection |
| Progress step | Status word and dot, step name, one line on who is doing it |
| Statement | Opens to show its proof. Its label is that of its weakest number |
| Stop button | Solid red, top right, on every tab |
| Attack result | Tricks stopped out of all tried, any that were not, then every response and trust before and after |
| Chain | One box for each step, with an arrow and a short line for every hand-over. A coloured edge and a word show its state |
| Card | One request, decision, agent or safety test on Home and Safety tests |
| Label on an answer | One plain sentence with a coloured edge, such as "Checked against your files" |

## States

| State | Shows |
|---|---|
| Empty | What to do next, such as "Nothing yet. Your answers will appear here." |
| Loading | Previous data stays visible |
| Error | What failed and how to fix it |
| Network stopped | Red banner across the page, with a **Start again** button |

## Wording

Plain words: "Pause agent", not "Revoke session". "Work failed", not "Negative settlement". Reasons are full sentences that name the agent and the cause.

## Accessibility

- Text contrast of at least 4.5:1.
- All controls work by keyboard, with visible focus.
- Real tables, headings and buttons.
- Respect reduced-motion settings.

## Safety in the interface

Agent names, reasons and submitted work are untrusted. Always display them as text, never as HTML.
