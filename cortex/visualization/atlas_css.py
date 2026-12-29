"""Стили автономной карты. Данные не подставляются в исполняемый код."""

CSS = r"""
:root {
  color-scheme: light dark;
  --paper: #f3f4f6;
  --ink: #191a1e;
  --card: #fff;
  --line: #dedfe4;
  --muted: #565963;
  --accent: #b31a32;
  --shade: #fff0f1;
  --plus: #136847;
  --good: #ebf9f1;
}
@media (prefers-color-scheme: dark) {
  :root {
    --ink: #f6f6f6;
    --paper: #101114;
    --card: #1b1c20;
    --line: #373941;
    --muted: #b7bac4;
    --accent: #ff8c9a;
    --shade: #38242c;
    --plus: #87e8b3;
    --good: #153528;
  }
}
* {
  box-sizing: border-box;
  min-width: 0;
}
body {
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font:
    14px/1.53 'Segoe UI',
    sans-serif;
  overflow-wrap: anywhere;
  font-variant-numeric: tabular-nums;
}
header,
nav,
main {
  padding-inline: clamp(14px, 3vw, 52px);
}
header {
  display: flex;
  align-items: center;
  gap: 12px 20px;
  flex-wrap: wrap;
  background: #101012;
  color: white;
  padding-block: 16px;
}
header b {
  font-size: 21px;
  letter-spacing: -0.7px;
}
b i {
  color: #ff4055;
  font-style: normal;
}
header span:last-child {
  margin-left: auto;
  color: #c5c6cb;
}
nav {
  background: var(--card);
  border-bottom: 1px solid var(--line);
  display: flex;
  gap: 0 20px;
  flex-wrap: wrap;
}
button,
input,
select {
  font: inherit;
  color: inherit;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 8px 11px;
  text-align: left;
  overflow-wrap: anywhere;
  max-width: 100%;
}
button,
summary,
select {
  cursor: pointer;
}
button:hover,
button[aria-pressed='true'] {
  color: var(--accent);
  background: var(--shade);
  border-color: var(--accent);
}
:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
nav button,
nav button[aria-pressed='true'] {
  background: none;
  border: none;
  border-bottom: 3px solid transparent;
  border-radius: 0;
  padding: 13px 0;
  font-weight: 600;
}
nav button[aria-pressed='true'] {
  border-color: var(--accent);
}
main {
  padding-block: 22px 40px;
}
h1,
h2,
p {
  margin: 0 0 9px;
}
h1 {
  font-size: 25px;
  letter-spacing: -0.5px;
}
h2 {
  font-size: 16px;
}
p,
small {
  color: var(--muted);
}
small {
  font-size: 12px;
  display: block;
}
code,
pre {
  font:
    13px/1.65 Consolas,
    monospace;
}
.panel,
details {
  padding: 16px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 12px;
  margin-bottom: 12px;
}
summary {
  font-weight: 600;
}
details[open] summary {
  margin-bottom: 15px;
}
.row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: center;
  margin-bottom: 12px;
}
.row input {
  flex: 1 1 200px;
}
.grid {
  display: grid;
  grid-template-columns: minmax(230px, 26%) minmax(0, 1fr);
  gap: 18px;
}
.stack {
  display: grid;
  gap: 7px;
  align-content: start;
}
.list {
  overflow: auto;
  max-height: 64vh;
  padding: 3px;
}
.map {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(120px, 0.85fr) minmax(0, 1fr);
  gap: 24px;
  padding-top: 10px;
  position: relative;
  isolation: isolate;
}
.map svg {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  z-index: -1;
}
.center {
  align-self: center;
  border-radius: 12px;
  border: 1px solid var(--accent);
  color: var(--accent);
  background: var(--shade);
  padding: 13px;
}
.center b {
  font-size: 17px;
}
.diff {
  max-height: 66vh;
  overflow: auto;
  white-space: pre;
  margin: 8px 0;
}
.diff span {
  display: block;
  width: max-content;
  min-width: 100%;
  padding-inline: 8px;
}
.add {
  color: var(--plus);
  background: var(--good);
}
.del {
  color: var(--accent);
  background: var(--shade);
}
.hunk {
  color: var(--muted);
  background: var(--paper);
}
.tag {
  color: var(--accent);
  font-weight: 600;
}
.cols {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 295px), 1fr));
  gap: 10px;
}
.cols .panel {
  margin: 0;
}
details p:last-child {
  margin-bottom: 0;
}
h2:not(:first-child) {
  margin-top: 16px;
}
@media (max-width: 850px) {
  .grid {
    grid-template-columns: 1fr;
  }
  .list {
    max-height: 185px;
  }
  nav {
    gap: 0 14px;
  }
  nav button {
    padding-block: 8px;
  }
  .map {
    gap: 15px;
  }
}
@media (max-width: 610px) {
  .map {
    grid-template-columns: 1fr;
  }
  .map svg {
    display: none;
  }
  .center {
    grid-row: 1;
  }
  header span:last-child {
    margin-left: 0;
  }
  main {
    padding-top: 14px;
  }
}
"""
