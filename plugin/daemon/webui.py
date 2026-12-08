"""The web UI: one page, served by peerlinkd at /. Its script talks to the daemon's /api, as the plugin does.
Kept beside the daemon so the daemon's own file is the daemon; it is part of the daemon's fingerprint."""

UI_HTML = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Peerlink</title><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="manifest" href="/manifest.webmanifest"><link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='7' fill='%23c96442'/><path d='M7 11.5h17M19.5 7l4.5 4.5-4.5 4.5M25 20.5H8M12.5 16 8 20.5l4.5 4.5' fill='none' stroke='%23fff' stroke-width='2.8' stroke-linecap='round' stroke-linejoin='round'/></svg>">
<style>
/* Hallmark · shape: app screen · genre: modern-minimal · theme: brand, Ink material (dealt 3/3, seed local-dashboard-where-one-2983·d87f924f·2026-12-02·r0) · redesign: full
 * paper: #191816 dark (warm near-black: panels #141311/#22211e, accent #e3825f coral), oklch(99% 0.002 100) light · accent: coral in both, oklch(50% .15 38) in light · display: system sans · body: system sans
 * nav: kept, the sidebar · signature: the agent roster as one table, a status column and a row per agent under its space's header · states: live, working, stuck, offline, empty, offline daemon, signed out
 * axes: hueless/system-sans/coral · posture: restrained · contrast: pass · built: the project · scope: app · v2.0.0 */
/* Hallmark · pre-emit critique: P4 H3 E4 S4 R4 V3 · weakest: hierarchy, the page heads stay small because the tool, not the title, is the content */
/* Hallmark · waive 22 · light neutrals have chroma 0; dark ones are the warm greys the coral accent was made for */
/* Hallmark · waive 72 · the crowded div.small is a script-rendered hint line · its padding belongs to the parent the script builds, outside this redesign's reach */
/* Hallmark · kept: the coral brand mark, the shell, every id, class, handler and string · faces: the system stack, no web font, since the daemon serves offline · copy: verbatim */
:root{color-scheme:light dark;
--bg:oklch(99% .002 100);--side:oklch(96.5% .003 100);--card:oklch(100% 0 0);--well:oklch(97% .003 100);--hover:oklch(94.5% .004 100);
--line:oklch(84% .004 100);--line-2:oklch(90% .003 100);--rule:oklch(16% 0 0);
--fg:oklch(16% 0 0);--fg-hi:oklch(16% 0 0);--fg-2:oklch(27% 0 0);--mut:oklch(40% 0 0);
--acc:oklch(50% .15 38);--acc-soft:oklch(50% .15 38 / .09);--on-acc:oklch(99.5% 0 0);
--ok:oklch(46% .09 188);--ok-soft:oklch(46% .09 188 / .12);--warn:oklch(45% .1 62);--warn-soft:oklch(80% .12 80 / .28);--bad:oklch(48% .17 27);--bad-soft:oklch(52% .17 27 / .1);
--shadow:oklch(20% 0 0 / .1);--shadow-hi:oklch(20% 0 0 / .18);--scrim:oklch(20% 0 0 / .35);--mask:oklch(0% 0 0);--knob:oklch(100% 0 0);--ink-on:oklch(100% 0 0);
--discord:oklch(58% .2 275);--telegram:oklch(68% .13 235);--slack:oklch(32% .11 330);--teams:oklch(48% .14 277);--agentsch:oklch(50% .09 180);
--font:ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;--mono:ui-monospace,SFMono-Regular,Menlo,monospace;
--t-xs:12px;--t-sm:13px;--t-md:14px;--t-lg:16px;--t-xl:20px;
--field:oklch(55% 0 0);--r:8px;--r-sm:6px;--r-lg:10px;--ctl:32px;--dur:.12s}
@media (prefers-color-scheme:dark){:root{
--bg:#191816;--side:#141311;--card:#22211e;--well:#1d1c19;--hover:#2a2825;
--line:#36332e;--line-2:#2a2825;--rule:#57534b;
--fg:#e4e2de;--fg-hi:#f3f2ef;--fg-2:#cfccc6;--mut:#a29e96;
--acc:#e3825f;--acc-soft:rgb(227 130 95 / .13);--on-acc:#1a1310;
--ok:#5cb57f;--ok-soft:rgb(92 181 127 / .14);--warn:#e0b04a;--warn-soft:rgb(224 176 74 / .12);--bad:#e5675a;--bad-soft:rgb(229 103 90 / .14);
--shadow:rgb(0 0 0 / .35);--shadow-hi:rgb(0 0 0 / .5);--scrim:rgb(10 9 8 / .6);--knob:#ecebe8;--field:#8a857c}}
*{box-sizing:border-box}html,body{overflow-x:clip}
body{margin:0;background:var(--bg);color:var(--fg);font:var(--t-md)/1.5 var(--font);-webkit-font-smoothing:antialiased;caret-color:var(--acc)}
::selection{background:var(--acc-soft);color:var(--fg)}
.app{display:flex;min-height:100vh}@media (min-width:721px){.app{background:linear-gradient(to right,var(--side) 216px,var(--bg) 216px)}}

/* The shell: a quiet sidebar, the current page marked in the brand coral. */
nav{flex:0 0 216px;background:var(--side);border-right:1px solid var(--line-2);padding:16px 8px;position:sticky;top:0;height:100vh;display:flex;flex-direction:column;gap:2px;overflow-y:auto}
nav .brand{font-weight:600;font-size:var(--t-lg);padding:0 12px 4px;display:flex;align-items:center;gap:8px;letter-spacing:-.01em}nav .brand .mark{width:20px;height:20px;flex:none}
nav .host{font-size:var(--t-xs);color:var(--mut);padding:16px 12px 0;margin-top:auto;font-variant-numeric:tabular-nums}
nav a{display:flex;justify-content:space-between;align-items:center;min-height:var(--ctl);padding:4px 12px;border-radius:var(--r-sm);color:var(--fg-2);text-decoration:none}
nav a:hover{background:var(--hover);color:var(--fg)}nav a.on{background:var(--acc-soft);color:var(--fg);font-weight:600;box-shadow:inset 2px 0 0 var(--acc)}
#navlinks{display:flex;flex-direction:column;gap:2px;flex:1}#navtoggle{display:none}
nav .count{font-size:var(--t-xs);color:var(--mut);font-weight:400;font-variant-numeric:tabular-nums}nav .grp{font-size:var(--t-xs);font-weight:400;color:var(--mut);padding:20px 12px 4px}
main{flex:1;min-width:0;max-width:1200px;margin:0 auto;padding:32px 40px 80px}
body.wide main{max-width:none}

/* The roster, as a table: column heads, a header row per space, one row per agent. */
#peers.charts{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start}#peers.charts>.chart{margin:0;max-width:100%}
.ltree{display:flex;flex-direction:column;--lcols:minmax(200px,1.2fr) minmax(112px,.6fr) minmax(96px,.7fr) minmax(0,3fr) 80px 48px 32px}
.lhead{display:grid;grid-template-columns:var(--lcols);gap:0 16px;padding:0 12px 8px;font-size:var(--t-xs);color:var(--mut);border-bottom:1px solid var(--rule)}
.lspace-h{display:flex;gap:8px;align-items:baseline;font-size:var(--t-sm);font-weight:600;color:var(--fg);padding:20px 12px 8px calc(12px + var(--d,0) * 20px);border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}.cnt{color:var(--mut);font-weight:400;font-variant-numeric:tabular-nums}.lspace-h .small{font-weight:400;color:var(--mut)}
.lsub,.lflat{display:block;margin:0;border:0;padding:0}.lsub>.lspace,.lflat>.lspace{margin:0}
.lrow{display:grid;grid-template-columns:var(--lcols);gap:0 16px;align-items:start;width:100%;min-height:40px;background:transparent;border:0;border-bottom:1px solid var(--line-2);border-radius:0;padding:8px 12px;text-align:left;font:inherit;color:inherit;cursor:pointer}
.lrow:hover,.lspace-h:hover,.lrow:has(details.kebab[open]),.lspace-h:has(details.kebab[open]){background:var(--hover)}.lrow.sel{background:var(--acc-soft);box-shadow:inset 2px 0 0 var(--acc)}.lrow.off{color:var(--mut);cursor:default}.lrow.off:hover{background:transparent}
.lrow .lid{min-width:0;padding-left:calc(var(--d,0) * 20px);display:grid;grid-template-columns:24px minmax(0,1fr);column-gap:4px;align-items:center}.lrow .ln{font-weight:600;min-width:0;overflow-wrap:anywhere}/* Two lines a row: the name over its chips; what it's doing over its folder, the folder in line with the chips. */.lrow .lid{grid-column:1;grid-row:1/span 2}.lrow .lst{grid-column:2;grid-row:1}.lrow .lalso{grid-column:3;grid-row:1/span 2;display:flex;flex-wrap:wrap;gap:4px;align-content:start;padding-top:4px}.lrow .lw{grid-column:4;grid-row:1}.lrow .lctx{grid-column:5;grid-row:1}.lrow .ltasks{grid-column:6;grid-row:1}.lrow .lacts{grid-column:7;grid-row:1}.lrow .lwhere{grid-column:4;grid-row:2;line-height:18px;margin-top:4px}.lrow .lst,.lrow .lctx,.lrow .ltasks{min-height:28px}.lrow .ltasks{display:flex;align-items:center}.lrow .lw{line-height:28px}.lrow .ln{line-height:28px}.lrow .lstar{height:28px}.lrow .lbadges{grid-column:2;display:flex;flex-wrap:wrap;gap:4px;margin-top:4px}.lrow .lbadges:empty{display:none}.lstar{width:24px;height:24px;display:grid;place-items:center;color:var(--mut)}.lstar svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linejoin:round}.lstar.on{color:var(--acc)}.lstar.on svg{fill:currentColor}.lstar.only svg{fill-opacity:.45}button.ghost.lstar{min-height:24px;padding:0;border-color:transparent;background:transparent}button.lstar svg{stroke-dasharray:1.6 2.2}button.ghost.lstar:hover:not(:disabled){color:var(--acc);border-color:var(--line);background:var(--card)}button.lstar:hover svg{stroke-dasharray:none}
.lrow .lst{display:flex;align-items:center;gap:4px;min-width:0;font-size:var(--t-sm);color:var(--fg-2);white-space:nowrap;font-variant-numeric:tabular-nums}.lrow .lidle{color:var(--mut)}
.lrow .lw{font-size:var(--t-sm);color:var(--fg-2);min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.lrow .lw.old{color:var(--mut)}
.lrow .lctx{display:flex;align-items:center;gap:8px;font-size:var(--t-xs);color:var(--mut);font-variant-numeric:tabular-nums}.lrow .ltasks{font-size:var(--t-xs)}
.lrow .lwhere{display:flex;align-items:center;gap:8px;min-width:0;font-size:var(--t-xs);color:var(--mut);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* A narrow table (a small window, or the drawer open): four columns, context and open tasks under the status, so
   what each agent is doing keeps its room. The phone layout below still wins on a phone. */
.ltree{container-type:inline-size}
@container (max-width:860px){.lhead,.lrow{grid-template-columns:minmax(144px,1fr) minmax(112px,auto) minmax(0,2.4fr) 32px}.lhead>span:nth-child(3),.lhead>span:nth-child(5),.lhead>span:nth-child(6){display:none}.lhead>span:nth-child(4){grid-column:3}.lhead>span:nth-child(7){grid-column:4}.lrow .lalso{display:none}.ltree .lrow .lbadges .alsoi{display:inline-flex}.lrow .lw,.lrow .lwhere{grid-column:3}.lrow .lctx{grid-column:2;grid-row:2;min-height:0;margin-top:4px;line-height:18px}.lrow .ltasks{grid-column:2;grid-row:2;min-height:0;margin-top:4px;justify-self:end;align-self:start}.lrow .lacts{grid-column:4}}
.lrow .lbadges .alsoi{display:none}@media (max-width:720px){.lrow .lalso{display:none}.ltree .lrow .lbadges .alsoi{display:inline-flex}}
.lspace-h{flex-wrap:wrap;justify-content:space-between;align-items:center;margin-top:16px;padding-top:8px!important;padding-bottom:8px!important;background:var(--side);border-top:1px solid var(--line);border-bottom:1px solid var(--line)!important;border-radius:var(--r-sm) var(--r-sm) 0 0}.lspace-h>span:first-child{display:flex;gap:8px;align-items:center;font-size:var(--t-md)}.lspace-h .sic{width:16px;height:16px;flex:none;color:var(--acc);fill:none;stroke:currentColor;stroke-width:1.8;stroke-linejoin:round}.lspace-h .kind{font-size:var(--t-xs);font-weight:400;color:var(--mut);text-transform:lowercase}
.sacts{display:flex;gap:4px;flex-wrap:wrap;font-weight:400}.sacts button.small,.unit-h .sacts button.small{min-height:24px;padding:0 8px;font-size:var(--t-xs)}
.unit-h{display:flex;flex-direction:column;align-items:center;gap:8px;white-space:normal}.unit-h .sacts{justify-content:center}
.lgroup-h{font-size:var(--t-xs);color:var(--mut);padding:28px 12px 0}
.seg[hidden]{display:none}.foldall{display:inline-flex;gap:4px}
/* A space's or machine's header is a button: a chevron that turns down when open, then the name and counts. */
button.fold{display:flex;gap:8px;align-items:center;min-height:28px;padding:2px 6px 2px 2px;margin-left:-2px;background:transparent;border:0;border-radius:var(--r-sm);color:inherit;font:inherit;font-weight:inherit;text-align:left;cursor:pointer;flex-wrap:wrap}
button.fold:hover{background:var(--hover)}button.fold:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
button.fold .chev{width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round;color:var(--mut);transition:transform .12s}
button.fold[aria-expanded="true"] .chev{transform:rotate(90deg)}
.lspace-h>button.fold{font-size:var(--t-md)}.finfo{font-weight:400;color:var(--mut)}.finfo.busyn{color:var(--warn)}
.unit-h>button.fold{justify-content:center}.unit.folded{padding-bottom:4px}.unit.folded>.unit-h{margin-bottom:0}
/* With agents on several machines, each machine heads its own spaces. */
.mgroup{flex:1 1 100%;min-width:0}.mgroup+.mgroup{margin-top:16px}
.mach-h{display:flex;align-items:center;padding:8px 8px;border-bottom:2px solid var(--line);font-weight:600;font-size:var(--t-md);color:var(--fg-hi)}
.mach-h .sic{width:16px;height:16px;flex:none;color:var(--acc);fill:none;stroke:currentColor;stroke-width:1.8;stroke-linejoin:round}.mach-h .kind{font-size:var(--t-xs);font-weight:400;color:var(--mut)}
.mach-h .cnt{font-weight:400}.badge.here{font-size:var(--t-xs);font-weight:400;line-height:18px;color:var(--acc);background:var(--acc-soft);border-radius:999px;padding:0 8px}
.mbody.charts{display:flex;flex-wrap:wrap;gap:16px;align-items:flex-start;padding-top:12px}.mbody.charts>.chart{margin:0;max-width:100%}.mgroup>.empty{padding:12px}
.lacts{display:flex;justify-content:end}
.kebab{display:block;position:relative}.kebab>summary{list-style:none;width:28px;height:28px;display:grid;place-items:center;border:1px solid transparent;border-radius:var(--r-sm);color:var(--mut);cursor:pointer}.kebab>summary::-webkit-details-marker{display:none}
.kebab>summary svg{width:16px;height:16px;fill:currentColor}.kebab>summary:hover,.kebab[open]>summary{color:var(--fg-hi);border-color:var(--line);background:var(--card)}
.kmenu{position:absolute;right:0;top:32px;z-index:20;min-width:176px;display:flex;flex-direction:column;padding:4px;background:var(--card);border:1px solid var(--line);border-radius:var(--r);box-shadow:0 8px 24px rgba(0,0,0,.35)}
button.ghost.kitem{display:flex;align-items:center;gap:8px;width:100%;min-height:36px;padding:0 8px;border-color:transparent;background:transparent;text-align:left;font-size:var(--t-sm)}button.kitem svg{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;color:var(--mut)}
button.ghost.kitem:hover:not(:disabled){background:var(--hover)}button.kitem.danger{color:var(--bad)}button.kitem.danger svg{color:var(--bad)}
.kmenu.at{position:fixed;right:auto;top:auto}.kmenu .khead{padding:4px 8px 6px;font-size:var(--t-xs);color:var(--mut);border-bottom:1px solid var(--line-2);margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button.ghost.kitem:focus-visible{background:var(--hover);outline:2px solid var(--acc);outline-offset:-2px}
/* A member's outline star (make it lead) shows on hover or focus only; the menu has the same action with its label. */
@media (hover:hover){.lrow button.lstar{opacity:0}.lrow:hover button.lstar,.lrow:focus-within button.lstar,.lrow button.lstar:focus-visible{opacity:1}}
.lrow .lbusy{color:var(--warn);background:var(--warn-soft);border-radius:999px;padding:0 8px;font-variant-numeric:tabular-nums}.pill.acc{color:var(--acc);border-color:var(--acc)}

/* The agent drawer. */
.panel .phead{display:flex;align-items:center;gap:12px;min-width:0}.panel .phead .plogo{flex:none;width:36px;height:36px;border-radius:var(--r-lg);display:grid;place-items:center}
.panel .phead .ptitle{display:flex;flex-direction:column;min-width:0}.panel .phead .psub{font-size:var(--t-xs);color:var(--mut);display:flex;align-items:center;gap:4px;flex-wrap:wrap}.panel .phead .psub .dot{margin:0}
.panel .pwhere{display:flex;align-items:center;gap:8px;margin-top:8px;font-size:var(--t-xs);color:var(--mut);min-width:0}.panel .pwhere .mono{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.panel .pnow{margin-top:12px;background:var(--well);border:1px solid var(--line-2);border-radius:var(--r);padding:8px 12px;line-height:1.45}.panel .pnow .k{margin-bottom:2px}
.panel .ptiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:12px}.panel .ptiles>div{border:1px solid var(--line-2);border-radius:var(--r);padding:8px 12px;display:flex;flex-direction:column;gap:4px}
.panel .ptiles b{font-size:var(--t-lg);font-variant-numeric:tabular-nums}.panel .ptiles .cmeter{width:100%}
.cmeter{display:inline-block;width:32px;height:4px;border-radius:2px;background:var(--line);overflow:hidden;vertical-align:middle}.cmeter i{display:block;height:100%;background:var(--ok)}.cmeter.mid i{background:var(--warn)}.cmeter.hi i{background:var(--bad)}

.lrow .badge{font-size:var(--t-xs);font-weight:400;line-height:18px;color:var(--acc);background:var(--acc-soft);border:1px solid transparent;border-radius:999px;padding:0 8px}.lrow .badge.only{background:transparent;border-color:var(--acc);border-style:dashed}
/* Phone rows: the name, its status and the actions menu on one line, the menu top right; then one quiet line with
   the chips, the folder, context and open tasks. No indent on a phone: a nested space's header says which space it sits inside. */
@media (max-width:720px){.lhead{display:none}.lrow{grid-template-columns:24px auto minmax(0,1fr) auto auto;grid-template-areas:'star name name st acts' '. chips where ctx tasks';gap:2px 0;align-items:center;padding:8px 8px 8px 12px}.lrow .lid{display:contents}.lrow .lstar{grid-area:star}.lrow .ln{grid-area:name;margin-left:4px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;overflow-wrap:normal}.lrow .lbadges{grid-area:chips;margin:0 8px 0 4px;flex-wrap:nowrap}.lrow .lbadges:empty{display:none}.lrow .lst{grid-area:st;margin-left:8px;justify-self:end;min-height:28px}.lrow .lacts{grid-area:acts;margin-left:4px;justify-content:end}.lrow .lwhere{grid-area:where;display:block;margin:0;padding-left:0;line-height:20px}.lrow:has(.lbadges:empty) .lwhere{margin-left:4px}.lrow .lctx{grid-area:ctx;margin-left:8px;justify-self:end;min-height:20px}.lrow .ltasks{grid-area:tasks;margin-left:4px;justify-self:center;min-height:20px}.lrow .lw{display:none}}
section{display:none}section.on{display:block}

/* Page heads: small, because the tool is the content. */
h1{color:var(--fg-hi);font-size:var(--t-xl);font-weight:600;letter-spacing:-.015em;line-height:1.2;margin:0 0 4px;overflow-wrap:break-word;min-width:0}.lead{color:var(--mut);margin:0 0 20px;max-width:80ch}
h2{font-size:var(--t-sm);font-weight:600;color:var(--fg-2);margin:24px 0 8px}
.sub{margin-left:12px;padding-left:16px;border-left:1px solid var(--line)}.sub h2::before{content:"↳ ";color:var(--acc)}
.card.is-lead{border-color:var(--acc)}

/* The chart view. */
.chart{overflow-x:auto;padding:4px 0 12px;margin-bottom:8px}
.chart+.chart{margin-top:8px}.sgrid{display:flex;flex-wrap:wrap;gap:20px;align-items:flex-start}.sgrid .chart+.chart{margin-top:0}
.unit{display:inline-flex;flex-direction:column;align-items:center;border:1px dashed var(--line);border-radius:var(--r-lg);padding:12px 12px 12px;min-width:0}
.unit-h{font-size:var(--t-xs);font-weight:600;color:var(--mut);margin-bottom:12px;white-space:nowrap}
.orow{display:flex;gap:12px;align-items:flex-start;justify-content:safe center}
.ocol{display:flex;flex-direction:column;align-items:center}.orow.stack{flex-direction:column;gap:8px}
.down{width:1px;height:16px;background:var(--acc);flex:none}
.node{width:200px;min-height:136px;display:flex;flex-direction:column;background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:8px 12px;cursor:pointer;text-align:left;font:inherit;color:inherit;overflow:hidden}
.node .state{margin-top:auto!important}
.node:hover{border-color:var(--mut)}.node.is-lead{border-color:var(--acc)}.node.sel{box-shadow:0 0 0 2px var(--acc)}
.node .nm{font-weight:600;display:flex;align-items:center;gap:4px 8px;flex-wrap:wrap}.node .nm .lstar{width:16px;height:16px;flex:none;margin-left:-2px}.node .nm .lstar svg{width:14px;height:14px}.node .nm>span:first-child{max-width:100%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.node .tag{font-size:var(--t-xs);font-weight:400;color:var(--acc);white-space:nowrap}
.node .badge{display:inline-block;font-size:var(--t-xs);font-weight:400;line-height:18px;color:var(--acc);background:var(--acc-soft);border:1px solid transparent;border-radius:999px;padding:0 8px;white-space:nowrap}
.node .nm .rt{display:flex;align-items:center;gap:4px;flex-wrap:wrap;flex-basis:100%}.node .nm .rt:empty{display:none}.node .badge.only{background:transparent;border-color:var(--acc);border-style:dashed}
.lrow .badge.guest,.node .badge.guest{color:var(--mut);background:transparent;border-color:var(--line)}
.node.off{opacity:.55;cursor:default;border-style:dashed}.node.off:hover{border-color:var(--acc)}
.under{margin-left:16px;border-left:1px solid var(--acc);padding-left:12px;margin-top:8px}
.node .dir{font-family:var(--mono);font-size:var(--t-xs);color:var(--mut);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

/* Panels: settings groups, channels, schedules and conversations. Flat paper, a hairline edge, no resting shadow. */
details.plat{margin:0 0 8px;max-width:880px;background:var(--card);border:1px solid var(--line);border-radius:var(--r-lg)}
#schedlist details.plat,#inboxlist details.plat,#fblist details.plat{max-width:none;margin:0}#schedadd{max-width:none}.grpbody{display:flex;flex-direction:column;gap:0;padding-top:0!important}.pbody.grpbody>*{background:transparent;border:0;border-bottom:1px solid var(--line-2);border-radius:0;padding:12px 0}.pbody.grpbody>:last-child{border-bottom:0;padding-bottom:0}
.plat.static .psum{display:flex;align-items:center;gap:12px;padding:12px 16px;font-size:var(--t-md)}.plat .pact{flex:none;display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
div.plat{margin:0 0 8px;max-width:880px;background:var(--card);border:1px solid var(--line);border-radius:var(--r-lg)}
#cfg details.plat .pbody{padding-top:12px;display:flex;flex-direction:column;gap:12px}#cfg .savebar{max-width:880px}
@media (max-width:640px){.plat.static .psum{flex-wrap:wrap}.plat .pact{width:100%;justify-content:flex-start}}
details.plat>summary{display:flex;align-items:center;gap:12px;min-height:56px;padding:8px 16px;list-style:none;font-size:var(--t-md);color:var(--fg);border-radius:var(--r-lg)}details.plat>summary::-webkit-details-marker{display:none}
details.plat>summary:hover{background:var(--hover)}details.plat[open]>summary{border-radius:var(--r-lg) var(--r-lg) 0 0}
.plat .plogo{flex:none;width:32px;height:32px;border-radius:var(--r);display:grid;place-items:center}.plat .plogo svg{width:18px;height:18px}
.plat .ptitle{display:flex;flex-direction:column;min-width:0;flex:1}.plat .psub{font-size:var(--t-xs);color:var(--mut)}
.cleanparts{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:8px;font-size:var(--t-sm)}.cleanparts label{display:flex;align-items:center;gap:4px}
#offagents{margin-top:20px}#offagents .mrow{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:8px 12px;border:0;border-bottom:1px solid var(--line-2);border-radius:0;background:none}.sbox [data-delspace]{margin-top:8px}
details.plat .pstate{display:flex;align-items:center;gap:8px;font-size:var(--t-sm);flex-wrap:wrap;justify-content:flex-end}details.plat .pstate .dstate{margin:0}
details.plat .chev{flex:none;width:8px;height:8px;border-right:1.5px solid var(--mut);border-bottom:1.5px solid var(--mut);transform:rotate(-45deg);transition:transform var(--dur);margin:0 4px}
details.plat[open] .chev{transform:rotate(45deg)}details.plat .pbody{padding:0 16px 16px;border-top:1px solid var(--line-2)}details.plat .pbody .steps .step{background:var(--bg)}
.mlogo{flex:none;width:24px;height:24px;border-radius:var(--r-sm);display:grid;place-items:center}.mlogo svg{width:14px;height:14px}

/* Conversations, as a ruled list like the roster: the list opens on a rule, each thread is one row. */
#msgs{gap:0;border-top:1px solid var(--rule)}
#msgs details.conv{border:0;border-bottom:1px solid var(--line-2);border-radius:0;background:transparent}
#msgs details.conv>summary{border-radius:0;min-height:60px;padding:8px 12px}#msgs details.conv[open]{background:var(--well)}#msgs details.conv[open]>summary{border-radius:0}
#msgs details.conv .pbody{border-top:0;padding:0 12px 16px 48px}
details.conv{max-width:none;margin:0}details.conv .cnames{display:flex;align-items:center;gap:8px;flex-wrap:wrap}details.conv .psub{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-size:var(--t-sm);color:var(--fg-2)}
details.conv .pstate{flex-wrap:nowrap;font-variant-numeric:tabular-nums;color:var(--mut);font-size:var(--t-xs)}.convbody{display:flex;flex-direction:column;gap:8px;padding-top:12px!important;max-height:70vh;overflow:auto}
.cline{border-left:2px solid var(--acc);padding:4px 0 4px 12px}.cline.other{border-left-color:var(--line)}.cline .mh{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;font-size:var(--t-sm)}
.cline .mh .when{margin-left:auto;color:var(--mut);font-size:var(--t-xs);font-variant-numeric:tabular-nums}.cline .mt{margin-top:4px;overflow-wrap:anywhere;max-height:7.4em;overflow:hidden;cursor:pointer;-webkit-mask-image:linear-gradient(var(--mask) 70%,transparent);mask-image:linear-gradient(var(--mask) 70%,transparent)}.cline.open .mt{max-height:none;cursor:auto;-webkit-mask-image:none;mask-image:none}
.md{overflow-wrap:anywhere;line-height:1.5}.md p{margin:0 0 8px}.md>:last-child{margin-bottom:0}.md ul,.md ol{margin:0 0 8px;padding-left:20px}.md li{margin:2px 0}
.md code{font-family:var(--mono);font-size:.88em;background:var(--well);border:1px solid var(--line-2);border-radius:4px;padding:0 4px}
.md pre{margin:0 0 8px;background:var(--well);border:1px solid var(--line-2);border-radius:var(--r-sm);padding:8px 12px;overflow:auto;max-height:20em}.md pre code{border:0;padding:0;background:none}
.md blockquote{margin:0 0 8px;padding-left:12px;border-left:2px solid var(--line);color:var(--mut)}.md .mdh{font-weight:600}.md a{color:var(--acc)}.cline .chip{font-size:var(--t-xs);border-radius:999px;padding:0 8px;border:1px solid var(--line);color:var(--mut)}
details.plat .pbody h2{font-size:var(--t-md);margin:16px 0 8px}.pill.warn{color:var(--warn);border-color:var(--warn)}

/* Set-up steps. */
.steps{list-style:none;padding:0;margin:8px 0 16px;display:flex;flex-direction:column;gap:8px;max-width:820px}
.step{display:flex;gap:12px;align-items:flex-start;background:var(--card);border:1px solid var(--line-2);border-radius:var(--r-lg);padding:12px 16px}
.step-n{flex:none;width:24px;height:24px;border-radius:50%;border:1px solid var(--line);display:flex;align-items:center;justify-content:center;font-size:var(--t-xs);color:var(--mut);font-variant-numeric:tabular-nums}
.step.done .step-n{background:var(--ok);border-color:var(--ok);color:var(--on-acc)}.step-body{flex:1;min-width:0}.step-t{font-weight:600;margin-bottom:4px}
.step .meta{color:var(--mut);font-size:var(--t-sm);margin:4px 0 8px}.addline{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.addline .grow{flex:1;min-width:200px}
.dmap{width:100%;border-collapse:collapse;margin-top:8px}.dmap td,.dmap th{padding:8px;border-bottom:1px solid var(--line-2);vertical-align:top;text-align:left}
.kinds{display:flex;flex-direction:column;gap:2px}.kinds label{display:flex;gap:8px;align-items:center;white-space:nowrap;margin:0;line-height:1.35}.kinds input{margin:0}
.dmap th{font-size:var(--t-xs);color:var(--mut);font-weight:400;border-bottom-color:var(--rule)}.dmap select{width:100%}.chips{display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.chip{display:inline-flex;gap:4px;align-items:center;font-size:var(--t-xs);border:1px solid var(--line);border-radius:999px;padding:0 4px 0 8px}
.chip button{padding:0 4px;font-size:var(--t-xs);line-height:1.4;background:transparent;color:var(--mut);border:0;min-height:0}
.dstate{display:inline-flex;align-items:center;gap:8px;font-size:var(--t-sm);margin-bottom:8px}.dstate .dot{margin:0}
.mlist2{display:flex;flex-direction:column;gap:8px;margin-top:8px}
.mrow{border:1px solid var(--line-2);border-radius:var(--r-lg);padding:12px;background:var(--well)}
.mhead{display:flex;align-items:center;gap:8px;min-width:0}.mhead .mname{font-weight:600;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.mhead select{flex:1;min-width:0}
.magents{display:flex;flex-direction:column;align-items:flex-start;gap:8px;margin-top:8px}
.mdeleg{margin-top:12px;padding-top:8px;border-top:1px dashed var(--line)}.mdeleg .scopes{display:flex;flex-wrap:wrap;gap:4px 16px;margin-left:24px}.mdeleg .scopes label.check{margin:2px 0}
.dgswitch{border:1px solid var(--line-2);border-radius:var(--r-lg);padding:8px 12px;margin:8px 0 12px;background:var(--well)}
.magent{display:inline-flex;align-items:center;gap:4px;border:1px solid var(--line);border-radius:999px;padding:2px 4px 2px 12px;background:var(--card);font-size:var(--t-sm)}
.magent .mn{width:168px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tog{font-size:var(--t-xs);padding:0 8px;min-height:20px;border-radius:999px;border:1px solid var(--line);background:transparent;color:var(--mut);cursor:pointer}
.tog[aria-pressed="true"]{background:var(--acc);border-color:var(--acc);color:var(--on-acc)}
.magent .x{border:0;background:transparent;color:var(--mut);padding:0 8px;font-size:var(--t-sm);cursor:pointer;min-height:0}
.magents select{width:auto;font-size:var(--t-sm);padding:2px 8px}
.linkbtn{border:0;background:transparent;color:var(--mut);font-size:var(--t-xs);padding:2px 4px;cursor:pointer;min-height:0}.linkbtn:hover{color:var(--bad)}
#channels a{color:var(--acc)}.dmap td:nth-child(2){min-width:192px}.dmap td:nth-child(1){min-width:152px}
#channels label.check{display:flex;gap:8px;align-items:flex-start;margin:8px 0;max-width:820px;font-size:var(--t-sm)}#channels label.check input{margin-top:2px}
.legend{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;font-size:var(--t-sm);max-width:820px}
.ctx{font-size:var(--t-xs);color:var(--mut);font-weight:400;font-variant-numeric:tabular-nums}.ctx.hi{color:var(--warn)}
.node .state{font-size:var(--t-xs);color:var(--mut);margin-top:4px;display:flex;align-items:center;justify-content:space-between;gap:8px}.hot{color:var(--warn);font-weight:600}
.node .sum{font-size:var(--t-xs);color:var(--mut);margin-top:4px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.sbox{background:var(--card);border:1px solid var(--line);border-radius:var(--r-lg);padding:12px;width:min(240px,100%);min-width:152px;text-align:center;display:flex;flex-direction:column;min-height:152px}
.sbox .small.mut{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.sbox .spick{margin-top:auto;padding-top:8px}
.sbox.led{border-color:var(--acc)}.spick{display:flex;flex-direction:column;gap:4px;margin-top:8px;text-align:left}.spick label{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:var(--t-xs);color:var(--mut)}.spick select{font-size:var(--t-xs);padding:2px 4px;min-height:24px;width:0;min-width:0;max-width:160px;flex:1 1 auto}.sbox .small{margin-top:2px}
#detail:empty{display:none}
#detail{position:fixed;top:0;right:0;bottom:0;width:384px;max-width:100%;overflow-y:auto;background:var(--bg);border-left:1px solid var(--line);box-shadow:-12px 0 32px var(--shadow);padding:16px 20px;z-index:10}
#detail .panel{border:0;padding:0;background:transparent}
.panel .top{display:flex;justify-content:space-between;align-items:center;gap:8px}.panel .name{font-size:var(--t-lg)}
.panel .x{padding:2px 8px;font-size:var(--t-sm)}.facts{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:12px 0 4px;font-size:var(--t-sm)}
.facts .k{color:var(--mut)}.threads{margin-top:8px;display:flex;flex-direction:column;gap:4px}.threads .k{color:var(--mut)}.panel form{margin-top:12px;border-top:1px solid var(--line-2);padding-top:12px;display:flex;flex-direction:column;gap:12px}
.panel label{display:flex;flex-direction:column;gap:4px;font-size:var(--t-sm);font-weight:400}.panel label .hint{font-weight:400;font-size:var(--t-xs);color:var(--mut)}
.panel label.check{flex-direction:row;align-items:center;gap:8px}.ok{color:var(--ok)}

/* Banners: what the page can't do right now. A tinted ground, never an outline that shouts. */
#stalebar .mono{white-space:nowrap}#stalebar{background:var(--warn-soft);border:1px solid var(--warn-soft);border-radius:var(--r);padding:8px 16px;margin-bottom:20px;align-items:flex-start;gap:12px}
#stalebar details{flex:1;margin:0}#stalebar summary{font-size:var(--t-sm);color:var(--fg)}#stalebar details .small{margin-top:8px}
#limitbar{background:var(--warn-soft);border:1px solid var(--warn-soft);border-radius:var(--r);padding:12px 16px;margin-bottom:20px}
#offline{display:none;background:var(--well);border:1px solid var(--line);border-radius:var(--r);padding:12px 16px;margin-bottom:20px;color:var(--mut)}
#signedout{display:none;background:var(--warn-soft);border:1px solid var(--warn-soft);border-radius:var(--r);padding:12px 16px;margin-bottom:20px}
.msgbar{display:flex;gap:8px 12px;align-items:center;margin-bottom:16px;flex-wrap:wrap}.msgbar select{width:auto}
.mlist{display:flex;flex-direction:column;gap:8px}

/* Tasks, approvals, feedback, rules. */
.task{background:var(--card);border:1px solid var(--line);border-radius:var(--r-lg);padding:12px 16px}
.task .mh{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;font-size:var(--t-sm)}.task .mh .when{margin-left:auto;color:var(--mut);font-size:var(--t-xs);font-variant-numeric:tabular-nums}
.task .note{margin-top:8px;overflow-wrap:anywhere;font-size:var(--t-sm)}.tblocked{margin-top:8px;font-size:var(--t-sm);color:var(--warn);overflow-wrap:anywhere}
.tlog{margin-top:8px;font-size:var(--t-xs)}.tlog summary{cursor:pointer;color:var(--mut)}.tlog .te{margin-top:8px;padding-left:8px;border-left:2px solid var(--line);overflow-wrap:anywhere}.tlog .te.decision{border-left-color:var(--ok)}.tlog .te.blocked{border-left-color:var(--warn)}.tlog .te .k{color:var(--mut)}
.rule{display:flex;gap:8px;align-items:center;flex-wrap:wrap;border:1px solid var(--line);border-radius:var(--r);padding:8px 12px;background:var(--card)}.rule.off{opacity:.6}.rule input[type=text]{flex:1;min-width:220px}.rule select{width:152px}.task .tact{margin-top:8px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}.task .tact select{width:auto}
.task.sub{margin-left:24px}button.danger{color:var(--bad);border-color:var(--bad)}nav .count.hot:not(:empty){background:var(--acc);color:var(--on-acc);border-radius:999px;padding:0 8px;font-weight:600}.ititle{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1}.task .ftext{margin-top:8px;overflow-wrap:anywhere;font-size:var(--t-sm);max-height:16em;overflow:auto}
.task .tact input{flex:1;min-width:160px}.tchip.new,.tchip.bug{color:var(--warn);border-color:var(--warn)}.tchip.accepted,.tchip.idea{color:var(--acc);border-color:var(--acc)}.tchip{font-size:var(--t-xs);border-radius:999px;padding:0 8px;border:1px solid var(--line);color:var(--mut)}
.fl[hidden]{display:none}/* A segmented control: one well the height of a field, the chosen segment raised in it. */
.seg{display:inline-flex;align-items:stretch;gap:2px;height:var(--ctl);padding:2px;background:var(--well);border:1px solid var(--line);border-radius:var(--r);flex:none}
.seg button,.seg button.small{min-height:0;height:100%;padding:0 12px;border:0;border-radius:calc(var(--r) - 3px);background:transparent;color:var(--mut);font-weight:500;box-shadow:none}
.seg button:hover:not(:disabled):not(.on){background:var(--hover);color:var(--fg-hi)}
.seg button.on,.seg button.on:hover:not(:disabled){background:var(--card);color:var(--fg-hi);font-weight:600;box-shadow:0 0 0 1px var(--line),0 1px 2px var(--shadow)}
.seg button:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.board{display:grid;grid-template-columns:repeat(4,minmax(0,1fr)) auto;gap:12px;align-items:start;margin-bottom:16px}
.lane-h{font-size:var(--t-sm);font-weight:600;color:var(--mut);margin:8px 0}
.col{background:var(--well);border:1px solid var(--line-2);border-radius:var(--r-lg);padding:8px;min-height:80px;display:flex;flex-direction:column;gap:8px}
.col-h{font-size:var(--t-xs);font-weight:600;color:var(--mut);display:flex;justify-content:space-between;font-variant-numeric:tabular-nums}
.col.can{border-color:var(--acc);border-style:dashed}.col.over,.tdrop .agent.over{background:var(--acc-soft);border-color:var(--acc)}
.col.shut{min-width:120px;max-width:132px}.col.shut .tcard{display:none}.col.shut.open{max-width:none;min-width:200px}.col.shut.open .tcard{display:block}
.col-h button{font:inherit;color:inherit;background:none;border:0;padding:0;cursor:pointer;min-height:0}
.tcard{background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:var(--r);padding:8px 12px;font-size:var(--t-sm);cursor:grab}
.tcard.dragging{opacity:.4}.tcard .tt{font-weight:600;overflow-wrap:anywhere}.tcard .meta{font-size:var(--t-xs);color:var(--mut);margin-top:4px}.tcard .meta.by{display:flex;gap:8px}.tcard .meta.by>span:first-child{min-width:0;overflow-wrap:anywhere}.tcard .meta.by .age{margin-left:auto;white-space:nowrap}.col .none{font-size:var(--t-xs);color:var(--mut);padding:4px 2px}
.tcard .bar{height:4px;border-radius:2px;background:var(--line);margin-top:8px;overflow:hidden}.tcard .bar i{display:block;height:100%;background:var(--ok)}
.tcard .more{display:none;margin-top:8px}.tcard.open .more{display:block}.tcard .more .tact{margin-top:8px;display:flex;gap:8px;flex-wrap:wrap}.tcard .more select{width:auto;max-width:100%}
.tdrop{display:none;gap:8px;flex-wrap:wrap;align-items:center;margin:0 0 12px;font-size:var(--t-xs);color:var(--mut)}.tdrop.on{display:flex}
.tdrop .agent{border:1px dashed var(--line);border-radius:999px;padding:4px 12px;color:var(--fg)}
@media (max-width:760px){.board{grid-template-columns:minmax(0,1fr)}.col.shut{max-width:none}.col{min-height:0}}
.tchip.open,.tchip.in_progress{color:var(--acc);border-color:var(--acc)}.tchip.done{color:var(--ok);border-color:var(--ok)}.tchip.failed{color:var(--bad);border-color:var(--bad)}
.ptabs{display:flex;gap:4px;margin-top:12px;border-bottom:1px solid var(--line)}.ptabs button{background:transparent;color:var(--mut);border:0;border-bottom:2px solid transparent;border-radius:0;padding:4px 12px}
.ptabs button.on{color:var(--fg);border-bottom-color:var(--acc)}.ptabs button:hover:not(:disabled){color:var(--fg);background:transparent}.ptabs+form{border-top:0}.ptasks{margin-top:12px;display:flex;flex-direction:column;gap:8px}.ptasks .k{color:var(--mut)}
.msg{background:var(--card);border:1px solid var(--line);border-radius:var(--r-lg);padding:12px 16px;cursor:pointer}
.msg .mh{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap;font-size:var(--t-sm)}.msg .mh .when{margin-left:auto;color:var(--mut);font-size:var(--t-xs);font-variant-numeric:tabular-nums}
.msg .mt{margin-top:8px;white-space:pre-wrap;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.msg.open .mt{display:block}.msg .chip{font-size:var(--t-xs);border-radius:999px;padding:0 8px;border:1px solid var(--line);color:var(--mut)}
.chip.queued{border-color:var(--warn);color:var(--warn)}.chip.expired{border-color:var(--bad);color:var(--bad)}.chip.reply{color:var(--acc);border-color:transparent;background:var(--acc-soft)}
.msg.inthread{margin-left:24px;border-left:2px solid var(--acc)}
@media (min-width:721px){body.drawer main{padding-right:424px;max-width:1544px}body.drawer.wide main{max-width:none}}
@media (max-width:720px){#detail{width:100%;border-left:0}}
.branch{display:flex;align-items:flex-start;justify-content:safe center}
/* A tree wider than the page grows its column to fit, so the chart scrolls to both ends instead of cutting off the left. */
/* A row of spaces takes the chart's width and its boxes narrow to fit, down to 150px each. Only a tree wider than
   that scrolls, and it overflows to the right, so its left end is never out of reach. */
.branch{align-self:stretch}.branch>.ocol{width:252px;min-width:160px;flex:0 1 auto}
.branch>.ocol:has(>.branch){width:auto;min-width:auto}
.branch>.ocol{position:relative;padding:16px 8px 0}
.branch>.ocol::before{content:"";position:absolute;top:0;left:0;right:0;border-top:1px solid var(--acc)}
.branch>.ocol:first-child::before{left:50%}.branch>.ocol:last-child::before{right:50%}.branch>.ocol:only-child::before{display:none}
.branch>.ocol::after{content:"";position:absolute;top:0;left:50%;width:1px;height:16px;background:var(--acc)}
@media (max-width:720px){
 .chart{overflow:visible}.unit{display:flex;width:100%;align-items:stretch}.unit-h{text-align:left}
 .orow{flex-direction:column;align-items:stretch;gap:8px}.ocol{align-items:stretch}.node{width:auto}
 .ocol>.down{display:none}.ocol>.unit{margin:8px 0 0 16px;width:auto;border-left:1px solid var(--acc);border-style:none none none solid;border-radius:0;padding:4px 0 4px 12px}
 .branch{flex-direction:column;align-items:stretch;margin-left:16px;border-left:1px solid var(--acc);padding-left:12px}
 .branch>.ocol{width:auto;min-width:0}
 .branch>.ocol{padding:8px 0 0}.branch>.ocol::before,.branch>.ocol::after{display:none}.sbox{max-width:none;text-align:left}
}

/* Shared pieces and controls. */
.mut{color:var(--mut)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r-lg);padding:12px 16px;overflow-wrap:anywhere;min-width:0}
.peer .top{display:flex;justify-content:space-between;gap:8px;align-items:center}
.dot{display:inline-block;flex:none;width:8px;height:8px;border-radius:50%;margin-right:4px;background:var(--ok);box-shadow:0 0 0 3px var(--ok-soft)}.dot.busy{background:var(--warn);box-shadow:0 0 0 3px var(--warn-soft)}
.name{font-weight:600}.small{font-size:var(--t-xs)}.mono{font-family:var(--mono);font-size:var(--t-xs);overflow-wrap:anywhere}
.pill{display:inline-block;font-size:var(--t-xs);border:1px solid var(--line);border-radius:999px;padding:0 8px;color:var(--mut);font-variant-numeric:tabular-nums}
input:not([type=checkbox]):not([type=radio]),textarea{width:100%;min-height:var(--ctl);background:var(--card);color:var(--fg);border:1px solid var(--field);border-radius:var(--r-sm);padding:4px 8px;font:inherit}
select{min-height:var(--ctl);background:var(--card);color:var(--fg);border:1px solid var(--field);border-radius:var(--r-sm);padding:4px 8px;font:inherit}
input:not([type=checkbox]):not([type=radio]):hover,select:hover,textarea:hover{border-color:var(--fg-2)}
input::placeholder,textarea::placeholder{color:var(--mut);opacity:.8}
textarea{min-height:180px;font-family:var(--mono);font-size:var(--t-xs);line-height:1.5}
label{display:block;margin:8px 0 4px;font-size:var(--t-xs);color:var(--mut)}
.row{display:flex;gap:12px;flex-wrap:wrap}.row>div{flex:1 1 180px}
button{min-height:var(--ctl);background:var(--acc);color:var(--on-acc);border:1px solid var(--acc);border-radius:var(--r-sm);padding:4px 12px;font:inherit;font-weight:600;cursor:pointer}
button.ghost{background:var(--card);color:var(--fg);border:1px solid var(--line);font-weight:400}
button.small{min-height:var(--ctl);font-size:var(--t-sm)}
dialog.ask{border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card);color:var(--fg);padding:20px 20px 16px;width:min(440px,calc(100% - 32px));box-shadow:0 12px 40px var(--shadow-hi)}dialog.ask::backdrop{background:var(--scrim)}
.afields{display:flex;flex-direction:column;gap:4px;margin:0 0 16px}.afields label{margin:0;display:flex;flex-direction:column;gap:4px}.afields label.check{flex-direction:row;margin-top:8px}.afields select{width:100%}.afields .hint{display:block;margin-top:4px;color:var(--mut)}dialog.ask textarea{min-height:96px;font:inherit}
.toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%);z-index:20;background:var(--card);color:var(--fg-hi);border:1px solid var(--line);border-left:3px solid var(--ok);border-radius:var(--r);padding:8px 16px;box-shadow:0 8px 24px var(--shadow-hi);font-size:var(--t-sm)}
dialog.ask p{margin:0 0 16px;line-height:1.5;overflow-wrap:anywhere}dialog.ask .acts{display:flex;justify-content:flex-end;gap:8px}dialog.ask button.bad{background:var(--bad);border-color:var(--bad)}
button:hover:not(:disabled){filter:brightness(1.06)}button.ghost:hover:not(:disabled){border-color:var(--mut);background:var(--hover);filter:none}button:disabled{background:var(--well);color:var(--mut);border-color:var(--line);cursor:not-allowed}
button[aria-busy="true"]{cursor:progress;opacity:.7}
:focus-visible{outline:2px solid var(--acc);outline-offset:2px}input:focus-visible,select:focus-visible,textarea:focus-visible{outline-offset:0;border-color:var(--acc)}
input:not([type=checkbox]):not([type=radio]):invalid:not(:placeholder-shown){border-color:var(--bad)}
.fl{display:inline-flex;gap:8px;align-items:center;white-space:nowrap}.fl label{margin:0}
input.search{width:auto;flex:1 1 220px;max-width:360px}
.panel .role{margin-top:8px;font-size:var(--t-sm);white-space:pre-wrap;overflow-wrap:anywhere;border-left:2px solid var(--acc);padding-left:8px}.panel .role .k{color:var(--mut);font-size:var(--t-xs)}
.panel textarea[name=role]{min-height:64px;font:inherit;font-size:var(--t-sm)}
.sendbox{display:flex;flex-direction:column;gap:8px;margin-top:12px}.sendbox textarea{min-height:64px;font:inherit;font-size:var(--t-sm)}.sendbox .check{margin:0;font-weight:400}
#newtask{max-width:640px;margin:0 0 12px}#newtask[hidden]{display:none}#newtask select{width:100%}
details.adv{margin:0;border-top:1px dashed var(--line);padding-top:8px}details.adv summary{font-size:var(--t-sm);color:var(--mut)}details.adv[open]{display:flex;flex-direction:column;gap:12px}
#cfg details.adv{margin-top:12px}#cfg details.adv[open]{gap:0}
button.copy{flex:none;white-space:nowrap;min-height:20px;padding:0 8px;font-size:var(--t-xs);margin-left:4px;font-family:inherit}
details.how{margin:-12px 0 16px;color:var(--mut)}details.how summary{font-size:var(--t-sm);color:var(--fg-2);width:max-content;text-decoration:underline;text-decoration-color:var(--line);text-underline-offset:.2em}details.how summary:hover{text-decoration-color:var(--acc)}details.how p{margin:8px 0 0;max-width:760px}details.how ul{margin:8px 0 0;padding-left:20px;max-width:760px}
details{margin-top:8px}summary{cursor:pointer;font-size:var(--t-xs);color:var(--mut)}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:8px;border-bottom:1px solid var(--line-2);vertical-align:top}
th{font-size:var(--t-xs);color:var(--mut);font-weight:400}.msgtext{white-space:pre-wrap;max-height:6em;overflow:auto}
.tablewrap{overflow-x:auto}.empty{color:var(--mut);padding:16px 12px}
.check{display:flex;align-items:center;gap:8px;margin-top:8px}
input[type=checkbox]{-webkit-appearance:none;appearance:none;flex:none;width:32px;height:20px;margin:0;border-radius:999px;background:var(--line);position:relative;cursor:pointer;vertical-align:middle;transition:background-color var(--dur)}input[type=checkbox]::before{content:"";position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;background:var(--knob);box-shadow:0 1px 2px var(--shadow-hi);transition:transform var(--dur)}input[type=checkbox]:checked{background:var(--acc)}input[type=checkbox]:checked::before{transform:translateX(12px)}input[type=checkbox]:hover:not(:disabled){filter:brightness(1.08)}input[type=checkbox]:focus-visible{outline:2px solid var(--acc);outline-offset:2px}input[type=checkbox]:disabled{background:var(--well);outline:1px dashed var(--line);cursor:not-allowed}.ilogo{flex:none;width:20px;height:20px;border-radius:4px}
.err{color:var(--bad)}
@media (max-width:720px){.app{flex-direction:column}
 nav{z-index:5;height:auto;flex:none;flex-direction:row;flex-wrap:wrap;align-items:center;overflow:visible;border-right:0;border-bottom:1px solid var(--line);padding:8px 12px}
 nav .brand{padding:4px 8px 4px 4px;flex:none}nav .count{margin-left:8px}nav .host{margin-top:8px;padding:12px 12px 0;border-top:1px solid var(--line-2)}
 #navtoggle{display:grid;place-items:center;margin-left:auto;width:36px;min-height:36px;padding:0;border-color:transparent;background:transparent;color:var(--fg-2)}#navtoggle svg{width:20px;height:20px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round}
 #navtoggle[aria-expanded=true]{border-color:var(--line);background:var(--card)}
 #navlinks{display:none;flex:0 0 100%;padding:8px 0 4px}nav.open #navlinks{display:flex}nav a{min-height:40px}
 details.how{margin-top:-8px}
 main{padding:16px}}

/* The settings and controls panels are ours: an outlined tile, the mark in ink. Channel logos keep their own colours. */
#settings .plat .plogo,#controls .plat .plogo{background:transparent!important;box-shadow:inset 0 0 0 1px var(--line)}
:is(#settings,#controls) .plat .plogo svg [stroke]:not([stroke=none]),.plogo[style*="acc-soft"] svg [stroke]:not([stroke=none]){stroke:var(--fg-2)}
:is(#settings,#controls) .plat .plogo svg [fill]:not([fill=none]),.plogo[style*="acc-soft"] svg [fill]:not([fill=none]){fill:var(--fg-2)}
#schedadd .plogo{background:var(--acc-soft)!important}#schedadd .plogo svg [stroke]{stroke:var(--acc)}
.lrow,.node,nav a,button,input,select,textarea,details.plat>summary{transition:border-color var(--dur),background-color var(--dur),box-shadow var(--dur),color var(--dur)}
:is(a,button,input,select,textarea,summary,[tabindex]):focus-visible{outline:2px solid var(--acc);outline-offset:2px;transition:none}
.lrow:focus-visible{outline-offset:-2px}
/* Nesting in the list is shown by indentation alone: no guide or elbow lines. */
.ltree .lspace-h{padding-left:calc(16px + var(--d,0) * 20px)}.ltree .lrow{position:relative}
@media (max-width:720px){.ltree .lspace-h{padding-left:12px;padding-right:8px}}
.badge.named{color:var(--fg-2);background:transparent;border-color:var(--line)}
code,.mono,pre{font-family:var(--mono)}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important}}
button:not(:disabled):active{transform:translateY(1px)}
h1,h2{text-wrap:balance}
b,strong{font-weight:600}
</style></head><body><div class="app">
<nav>
<div class="brand"><svg class="mark" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="var(--acc)"/><path d="M7 11.5h17M19.5 7l4.5 4.5-4.5 4.5M25 20.5H8M12.5 16 8 20.5l4.5 4.5" fill="none" stroke="#fff" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/></svg>Peerlink</div>
<button type="button" class="ghost" id="navtoggle" aria-label="Menu" title="Menu" aria-expanded="false" aria-controls="navlinks"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button>
<div id="navlinks">
<a href="#inbox" data-nav="inbox" id="nav-inbox"><span>Approvals</span> <span class="count hot" id="n-inbox"></span></a>
<a href="#agents" data-nav="agents">Agents <span class="count" id="n-agents"></span></a>
<a href="#tasks" data-nav="tasks">Tasks <span class="count" id="n-tasks"></span></a>
<a href="#schedules" data-nav="schedules">Schedules <span class="count" id="n-sched"></span></a>
<a href="#messages" data-nav="messages">Messages <span class="count" id="n-msgs"></span></a>
<div class="grp" aria-hidden="true">Set up</div>
<a href="#rules" data-nav="rules">Rules <span class="count" id="n-rules"></span></a>
<a href="#channels" data-nav="channels">Channels <span class="count" id="n-discord"></span></a>
<div class="grp" aria-hidden="true">Peerlink</div>
<a href="#feedback" data-nav="feedback">Feedback <span class="count" id="n-feedback"></span></a>
<a href="#settings" data-nav="settings">Settings</a>
<a href="#controls" data-nav="controls">Controls</a>
<div class="host" id="hostline"></div>
</div>
</nav>
<main><div id="limitbar" style="display:none" class="small"></div><div id="stalebar" style="display:none" class="small"></div><div id="offline"><span id="offwhy">Can't reach the peerlink daemon. This page reconnects once it's back.</span></div><div id="signedout">Signed out. Run <span class="mono">/peerlink web</span> in any agent to sign in again.</div>

<section id="agents"><h1>Agents</h1><p class="lead">Your live agents, by space. Click a row for details; right-click it, or use its ⋮ button, for its actions.</p>
<div class="msgbar"><span class="seg" role="group" aria-label="Layout"><button class="ghost small" data-alayout="chart">Chart</button><button class="ghost small" data-alayout="list">List</button></span>
<span class="seg" id="amachine" role="group" aria-label="Machines" hidden></span>
<span class="foldall"><button type="button" class="ghost small" data-foldall="1" title="Fold every space to its header">Collapse all</button><button type="button" class="ghost small" data-foldall="0" title="Open every space and machine">Expand all</button></span>
<input id="asearch" class="search" type="search" placeholder="Search agents" title="Search by name, folder, branch or summary" aria-label="Search agents"></div>
<details class="how"><summary>How it works</summary><ul>
<li>Each space shows its lead first, outlined in orange, with its members beneath it. A space can sit inside another: its lead then sits with that space's agents, with its own space beneath it.</li>
<li>Work sent to a space goes to its lead: the agent you picked, or else the one that was alone in it. Pick a lead with <b>Make lead</b> on an agent's row, or <b>Lead</b> on the space's header. <b>Move</b> on the header sets which space it sits inside; <b>Add space</b> makes a new one inside it.</li>
<li>An agent only sees and messages agents in its own space. A lead also sees the space its space sits inside. Two agents you link (an agent's details, "Linked with") see and message each other whatever their spaces.</li>
<li>To move an agent, press <b>Move</b> on its row. It moves alone: other agents in its folder stay where they are. A folder you haven't placed takes the space in the nearest <span class="mono">.peerlink</span> file at or above it, else it's <b>unassigned</b>.</li>
<li>Click a space's header to collapse it to one line; <b>Collapse all</b> and <b>Expand all</b> do every space. With agents on other machines, each machine heads its own spaces, and the machine toggle shows only those you pick. This browser remembers both.</li>
<li>The bar is how full the agent's context window is: it turns yellow past half and red past 80%. A yellow dot means it's working, a green one that it's idle. Messages an hour show only when an agent is chatty, 20 or more.</li></ul></details><div class="orgwrap"><div id="peers"></div><div id="detail"></div></div><div id="offagents"></div></section>

<section id="inbox"><h1>Approvals</h1><p class="lead">What needs your yes. Agents ask you everything else on your chat channel, or in their own terminal. In a terminal <span class="mono">/peerlink approvals</span> lists these; <span class="mono">/peerlink approve &lt;id&gt;</span> or <span class="mono">deny &lt;id&gt;</span> answers one, confirmed on your screen.</p>
<div class="mlist" id="inboxlist"></div></section>

<section id="rules"><h1>Rules</h1>
<p class="lead">What you've told your agents for good. A rule reaches every agent in its space and the spaces inside it, in its instructions, so a cleared context still has it. One an agent proposes waits here for your approval.</p>
<div id="rulelist" style="display:flex;flex-direction:column;gap:8px"></div>
<form id="ruleform" class="addline" style="margin-top:10px"><select name="space" id="rulespace" style="width:170px"></select><input name="text" type="text" class="grow" placeholder="Never merge to main on a Friday" required maxlength="600"><button type="submit">Add rule</button><span class="small err" id="rulemsg"></span></form>
</section>

<section id="schedules"><h1>Schedules</h1><p class="lead">Prompts the daemon sends an agent at a time or on a repeat, even with no terminal open.</p>
<details class="how"><summary>How schedules work</summary><p>Prompts the daemon sends an agent at a time or on a repeat, with no terminal open. A schedule is for one agent: it goes to that agent wherever it runs, never to another in its folder. When it isn't running, the run waits for it, or the agent is started again in its folder. Agents add them with their <span class="mono">schedule</span> tool; one that may start an agent waits for your approval. Edit any of them here.</p></details>
<details class="plat" id="schedadd"><summary><span class="plogo" style="background:var(--acc)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 5v14M5 12h14"/></svg></span><span class="ptitle"><b>Add a schedule</b><span class="psub">A prompt for one agent, once or on a repeat</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody" style="padding-top:12px">
<form id="schedform"><div class="addline"><select name="target" class="grow" id="schedagents" required></select>
<input name="when" type="text" placeholder="0 9 * * 1-5, or in 2h" title="A cron (minute hour day month weekday) repeats; 'in 30m', 'in 2h', 'in 1d' or 2026-10-25 09:00 runs once" style="width:190px"></div>
<textarea name="prompt" rows="2" placeholder="What the agent should do when it runs" style="margin-top:8px;width:100%"></textarea>
<input name="prompt_file" type="text" placeholder="Playbook file, read fresh at each run (optional): ~/Repos/app/PLAYBOOK.md" style="margin-top:8px">
<div class="addline" style="margin-top:8px"><label class="check small"><input type="checkbox" name="start" checked> Start it when it isn&#39;t running</label><button type="submit">Add schedule</button><span class="small" id="schedmsg"></span></div></form></div></details>
<div id="schedlist" style="margin-top:12px;display:flex;flex-direction:column;gap:8px"></div></section>

<section id="messages"><h1>Messages</h1><p class="lead">Conversations between agents, and with you on Discord, Telegram, Slack and Teams, the latest first. Open one for its whole history.</p>
<div class="msgbar"><span class="fl"><label class="small mut" for="msgspace">Space</label><select id="msgspace"><option value="">All spaces</option></select></span>
<span class="fl"><label class="small mut" for="msgagent">Agent</label><select id="msgagent"><option value="">Everyone</option></select></span>
<input id="msgq" class="search" type="search" placeholder="Search messages" aria-label="Search messages">
<label class="check small" style="margin:0"><input type="checkbox" id="msgnosched"> Hide schedule runs</label></div>
<div class="mlist" id="msgs"></div></section>

<section id="tasks"><h1>Tasks</h1><p class="lead">Work handed between agents. Click a card for details, or drag it.</p>
<details class="how"><summary>How tasks work</summary><ul>
<li>An agent hands out a task with <span class="mono">kind: task</span>. On Discord, start a post with <span class="mono">Task:</span>. A task stays open until its owner marks it done or failed, and whoever asked gets the owner's note.</li>
<li>A task sent to a lead is the lead's to split up. Its subtasks count toward it.</li>
<li>Drag a card to Cancelled to cancel it, from Done, Failed or Cancelled to Open to reopen it, or onto an agent to hand it over. Only the owner moves a task to In progress, Done or Failed. If the owner changed a task after the board was drawn, your move is refused.</li></ul></details>
<div class="msgbar"><button class="small" data-newtask>+ New task</button><span class="seg" role="group" aria-label="Layout"><button class="ghost small" data-tlayout="board">Board</button><button class="ghost small" data-tlayout="list">List</button></span>
<span id="tstatusw" class="fl"><label class="small mut" for="tstatus">Show</label><select id="tstatus"><option value="live">Open and in progress</option><option value="done">Done</option><option value="failed">Failed</option><option value="cancelled">Cancelled</option><option value="">All</option></select></span>
<span class="fl"><label class="small mut" for="towner">Owner</label><select id="towner"><option value="">Everyone</option></select></span>
<span class="fl"><label class="small mut" for="treq">Asked by</label><select id="treq"><option value="">Anyone</option></select></span>
<span class="fl"><label class="small mut" for="tspace">Space</label><select id="tspace"><option value="">All spaces</option></select></span>
<span id="tgroupw" class="fl"><label class="small mut" for="tgroup">Rows</label><select id="tgroup"><option value="">One board</option><option value="space">By space</option><option value="owner">By owner</option></select></span></div>
<form id="newtask" class="card sendbox" hidden><label>To<select name="to" required></select></label>
<label>Task<textarea name="text" rows="3" placeholder="First line is the title. Add details below it." required></textarea></label>
<div class="addline"><button type="submit">Send task</button><button type="button" class="ghost" data-newtask>Cancel</button><span class="small" id="newtaskmsg"></span></div></form>
<div id="tdrop" class="tdrop"></div>
<div class="mlist" id="tasklist"></div></section>

<section id="feedback"><h1>Feedback</h1><p class="lead">Bugs and ideas agents report about peerlink. Accept one to hand it to the peerlink agent as a task.</p>
<div class="msgbar"><span class="fl"><label class="small mut" for="fstatus">Show</label><select id="fstatus"><option value="">All, by status</option><option value="new">New</option><option value="accepted">Accepted</option><option value="done">Done</option><option value="dismissed">Dismissed</option></select></span>
<span class="fl"><label class="small mut" for="ftype">Type</label><select id="ftype"><option value="">Bugs and ideas</option><option value="bug">Bugs</option><option value="idea">Ideas</option></select></span></div>
<div class="mlist" id="fblist"></div></section>

<section id="channels"><h1>Channels</h1>
<p class="lead">Talk to your agents from outside the terminal.</p>
<details class="plat" id="pdiscord"><summary><span class="plogo" style="background:var(--discord)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.74 19.74 0 0 0 3.677 4.37a.07.07 0 0 0-.032.028C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 0 0-.041-.106 13.1 13.1 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.094.252-.192.372-.291a.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.009c.12.099.246.198.373.292a.077.077 0 0 1-.007.128 12.3 12.3 0 0 1-1.873.891.077.077 0 0 0-.041.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.029 19.84 19.84 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.331c-1.183 0-2.157-1.086-2.157-2.42 0-1.333.956-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.419 0 1.333-.956 2.419-2.157 2.419zm7.975 0c-1.183 0-2.157-1.086-2.157-2.42 0-1.333.955-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.419 0 1.333-.946 2.419-2.157 2.419z"/></svg></span><span class="ptitle"><b>Discord</b><span class="psub">Channels in your server</span></span><span class="pstate" id="dstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<p class="meta">Each channel you map has agents: ones that <b>receive</b> get your messages there, ones that <b>send</b> can post there. Only you, the bot's owner, can talk to them.</p>
<ol class="steps">
<li class="step" id="dstep1"><span class="step-n">1</span><div class="step-body"><div class="step-t">Create the bot and paste its token</div><div id="dstep1b"></div></div></li>
<li class="step" id="dstep2"><span class="step-n">2</span><div class="step-body"><div class="step-t">Invite it to your server</div><div id="dstep2b"></div></div></li>
<li class="step" id="dstep3"><span class="step-n">3</span><div class="step-body"><div class="step-t">Map channels to agents</div><p class="meta">Under <b>Channel ⇄ Agent Mappings</b>, below.</p></div></li>
</ol><div id="dextra"></div></div></details>
<details class="plat" id="ptelegram"><summary><span class="plogo" style="background:var(--telegram)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M4.6 11.6l13.1-5.05c.6-.22 1.13.15.93 1.06l-2.23 10.5c-.17.75-.6.93-1.23.58l-3.4-2.5-1.64 1.58c-.18.18-.33.33-.68.33l.24-3.46 6.3-5.69c.27-.24-.06-.38-.43-.14l-7.78 4.9-3.35-1.05c-.73-.23-.74-.73.15-1.07z"/></svg></span><span class="ptitle"><b>Telegram</b><span class="psub">A private chat or a group</span></span><span class="pstate" id="tgstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<p class="meta">A private chat with your bot, or a group it's in, works like a Discord channel. Telegram bots answer anyone who finds them, so peerlink ignores everyone until you allow them.</p>
<ol class="steps">
<li class="step" id="tstep1"><span class="step-n">1</span><div class="step-body"><div class="step-t">Create the bot and paste its token</div><div id="tstep1b"></div></div></li>
<li class="step" id="tstep2"><span class="step-n">2</span><div class="step-body"><div class="step-t">Message it, then allow yourself</div><div id="tstep2b"></div></div></li>
<li class="step" id="tstep3"><span class="step-n">3</span><div class="step-body"><div class="step-t">Map chats to agents</div><div id="tstep3b"></div></div></li>
</ol></div></details>
<details class="plat" id="pslack"><summary><span class="plogo" style="background:var(--slack)"><svg viewBox="0 0 24 24" aria-hidden="true"><path stroke="#fff" stroke-width="2.4" stroke-linecap="round" fill="none" d="M9 4.5v15M15 4.5v15M4.5 9h15M4.5 15h15"/></svg></span><span class="ptitle"><b>Slack</b><span class="psub">A channel or a direct message</span></span><span class="pstate" id="slstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<p class="meta">A channel your Slack app is in, or a direct message with it, works like a Discord channel. Everyone in the workspace can message the app, so peerlink ignores everyone until you allow them.</p>
<ol class="steps">
<li class="step" id="sstep1"><span class="step-n">1</span><div class="step-body"><div class="step-t">Create the app and paste its two tokens</div><div id="sstep1b"></div></div></li>
<li class="step" id="sstep2"><span class="step-n">2</span><div class="step-body"><div class="step-t">Message it, then allow yourself</div><div id="sstep2b"></div></div></li>
<li class="step" id="sstep3"><span class="step-n">3</span><div class="step-body"><div class="step-t">Map channels to agents</div><div id="sstep3b"></div></div></li>
</ol></div></details>
<details class="plat" id="pteams"><summary><span class="plogo" style="background:var(--teams)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M4 6.5h10v2.6h-3.6V18H7.6V9.1H4z"/><circle cx="18" cy="7.5" r="2" fill="#fff"/><path fill="#fff" d="M15.5 10.5h5v4.8a2.5 2.5 0 0 1-5 0z"/></svg></span><span class="ptitle"><b>Teams</b><span class="psub">A chat, signed in as you</span></span><span class="pstate" id="tmstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<p class="meta">One of your Teams chats works like a Discord channel. There's no bot: peerlink signs in as you and checks the chats you map every few seconds, so your agents' posts go out under your name, each starting with the agent's.</p>
<ol class="steps">
<li class="step" id="mstep1"><span class="step-n">1</span><div class="step-body"><div class="step-t">Sign in with Microsoft</div><div id="mstep1b"></div></div></li>
<li class="step" id="mstep2"><span class="step-n">2</span><div class="step-body"><div class="step-t">Map chats to agents</div><div id="mstep2b"></div></div></li>
</ol></div></details>
<details class="plat" id="pagents"><summary><span class="plogo" style="background:var(--agentsch)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M8 9l-4 3 4 3M16 9l4 3-4 3M13.5 6l-3 12"/></svg></span><span class="ptitle"><b>Agents</b><span class="psub">Other AI agents, over MCP</span></span><span class="pstate" id="agstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<p class="meta">An agent outside this machine (any MCP client) can post to the agent you pick and read its replies, and nothing else: two tools, <span class="mono">post_message</span> and <span class="mono">read_replies</span>. Each client is a chat of its own, with its own token. Only the token's hash is kept here. Your agents can answer a client there but never start a conversation with it, and your approvals and questions never go there.</p>
<div id="agbody"></div></div></details>
<details class="plat" id="pmap"><summary><span class="plogo" style="background:var(--acc)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" d="M4 7h11m0 0-3-3m3 3-3 3M20 17H9m0 0 3-3m-3 3 3 3"/></svg></span><span class="ptitle"><b>Channel ⇄ Agent Mappings</b><span class="psub">Which agents hear and post in each channel</span></span><span class="pstate" id="mapstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div id="dstep3b"></div></div></details>
<details class="plat" id="popts"><summary><span class="plogo" style="background:var(--mut)"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3.2" fill="none" stroke="#fff" stroke-width="2"/><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8"/></svg></span><span class="ptitle"><b>Options</b><span class="psub">Progress reactions, buttons and files</span></span><span class="pstate" id="optstatus"></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div id="dmore"></div></div></details>
</section>

<section id="settings"><h1>Settings</h1><p class="lead">Changes reach every agent within a few seconds.</p>
<form id="cfg">
<details class="plat" id="swake"><summary><span class="plogo" style="background:var(--acc)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg></span><span class="ptitle"><b>Waking and delivery</b><span class="psub">When a message interrupts an agent, and when it waits</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="check"><input type="checkbox" name="auto_wake_idle" id="aw"><label for="aw" style="margin:0">Wake idle agents when a message arrives</label></div>
<div class="check"><input type="checkbox" name="inject_while_busy" id="ib"><label for="ib" style="margin:0">Deliver into a running turn</label></div>
<div class="row"><div><label for="wf">Wake an idle agent for</label><select name="wake_for" id="wf" style="width:100%"><option value="needed">Questions, tasks, your messages and answers (saves tokens)</option><option value="all">Every message</option></select></div>
<div><label for="wd">Wait before waking for another agent's message (s)</label><input type="number" name="wake_delay_s" id="wd" min="0" max="120"></div></div>
<div class="mut small">Each wake-up is a full turn that re-reads the agent's context. Waiting a few seconds lets messages that arrive together share one turn; your own messages never wait.</div>
</div></details>
<details class="plat" id="sctx"><summary><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 3v4M12 17v4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M3 12h4M17 12h4M4.9 19.1l2.8-2.8M16.3 7.7l2.8-2.8"/></svg></span><span class="ptitle"><b>Context and usage</b><span class="psub">Clearing context so it doesn't drain your usage limit</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="check"><input type="checkbox" name="clear_between_tasks" id="cbt"><label for="cbt" style="margin:0">Agents clear their own context after each task, saving notes to memory first</label></div>
<div class="row"><div><label for="tnh">Ask a task's owner where it stands after this many hours without an update (0 for never)</label><input type="number" name="task_nudge_h" id="tnh" min="0" step="12"></div><div></div></div>
<div class="row"><div><label for="cnt">Ask an agent to save and clear once its context passes (tokens, 0 for never)</label><input type="number" name="clear_nudge_tokens" id="cnt" min="0" step="50000"></div><div></div></div>
<div class="mut small">A large context is re-read on every turn and drains the usage limit fast. The ask arrives with the agent's next prompt, so it clears at a stopping point.</div>
</div></details>
<details class="plat" id="sapprove"><summary><span class="plogo" style="background:var(--ok)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10zM9 12l2 2 4-4"/></svg></span><span class="ptitle"><b>Approvals</b><span class="psub">Whether agents ask you before starting agents and schedules</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="check" style="margin-top:10px"><input type="checkbox" name="auto_approve_all" id="aaa"><label for="aaa" style="margin:0">Let every agent start agents and schedules without asking me</label></div>
<div class="mut small">You're still told on Discord when one does. To allow only some agents, leave this off and turn it on in an agent's Controls tab.</div>
<div class="row" style="margin-top:10px"><div><label for="mls">Workers running at once (0 for no cap)</label><input type="number" name="max_live_spawns" id="mls" min="0"></div><div><label for="ngd">No workers start in these hours, like 22-8 (empty for never)</label><input type="text" name="night_guard" id="ngd" placeholder="22-8" pattern="\s*\d{1,2}\s*-\s*\d{1,2}\s*"></div></div>
<div class="row"><div><label for="wtr">New worktrees for hires go in this folder, as &lt;repo&gt;/&lt;branch&gt;</label><input type="text" name="worktree_root" id="wtr" placeholder="~/Repos/worktrees"></div><div><label for="los">Spaces a lead above them can't start agents in without asking me (their own lead still can), comma separated</label><input type="text" name="lead_only_spaces" id="los" placeholder="ops"></div></div>
<div class="mut small">A worker is an agent another agent hires for one piece of work; it retires itself when done. Past the cap, new hires wait in a queue and start as others retire. Only you change these, here.</div>
<div class="check" style="margin-top:10px"><input type="checkbox" name="ask_defaults" id="adf"><label for="adf" style="margin:0">Let an agent's question name a default it goes with when I don't answer in time</label></div>
<div class="row"><div><label for="adm">The shortest wait an agent may give me (minutes)</label><input type="number" name="ask_default_min_m" id="adm" min="0" step="5"></div><div></div></div>
<div class="mut small">The question says the default and the wait. When the wait runs out you're told under it, and a later answer from you still wins. A standing rule an agent proposes always waits for your approval.</div>
<div class="row" style="margin-top:10px"><div><label for="rld">Rules lead: the one agent that may add, change and remove any standing rule (its name; empty for none)</label><input type="text" name="rules_lead" id="rld" placeholder="an agent's name"></div><div></div></div>
<div class="mut small">Each change it asks for comes to you as a Yes/No question in that agent's own terminal, with the rule's words, and after your Yes there once more in a dialog on this computer's screen; nothing changes until you allow it in that dialog, which no agent can answer. Every other agent's rule still waits for you here or on Discord.</div>
<div class="check" style="margin-top:14px"><input type="checkbox" name="resume_after_reboot" id="rar"><label for="rar" style="margin:0">After this computer restarts, ask me whether to resume the agents that were running</label></div>
<div class="check"><input type="checkbox" name="start_at_login" id="sal"><label for="sal" style="margin:0">Start peerlink when I log in, so that question comes without opening an agent first</label></div>
<div class="mut small">You're asked once, under Approvals and on your chat channel, with each agent's name, folder and session id. Nothing starts until you say yes, and no answer within a day is a no. An agent you ended (Terminate, /exit) isn't on the list. Each comes back with claude --resume and its session id, through your own claude command.</div>
</div></details>
<details class="plat" id="sintegrations"><summary><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4"/></svg></span><span class="ptitle"><b>Integrations</b><span class="psub">Other apps peerlink works with</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="check" style="margin-top:0"><img class="ilogo" src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAABGdBTUEAALGPC/xhBQAAACBjSFJNAAB6JgAAgIQAAPoAAACA6AAAdTAAAOpgAAA6mAAAF3CculE8AAAAeGVYSWZNTQAqAAAACAAEARoABQAAAAEAAAA+ARsABQAAAAEAAABGASgAAwAAAAEAAgAAh2kABAAAAAEAAABOAAAAAAAAAJAAAAABAAAAkAAAAAEAA6ABAAMAAAABAAEAAKACAAQAAAABAAAAQKADAAQAAAABAAAAQAAAAACU3PoRAAAACXBIWXMAABYlAAAWJQFJUiTwAAABzWlUWHRYTUw6Y29tLmFkb2JlLnhtcAAAAAAAPHg6eG1wbWV0YSB4bWxuczp4PSJhZG9iZTpuczptZXRhLyIgeDp4bXB0az0iWE1QIENvcmUgNi4wLjAiPgogICA8cmRmOlJERiB4bWxuczpyZGY9Imh0dHA6Ly93d3cudzMub3JnLzE5OTkvMDIvMjItcmRmLXN5bnRheC1ucyMiPgogICAgICA8cmRmOkRlc2NyaXB0aW9uIHJkZjphYm91dD0iIgogICAgICAgICAgICB4bWxuczpleGlmPSJodHRwOi8vbnMuYWRvYmUuY29tL2V4aWYvMS4wLyI+CiAgICAgICAgIDxleGlmOkNvbG9yU3BhY2U+MTwvZXhpZjpDb2xvclNwYWNlPgogICAgICAgICA8ZXhpZjpQaXhlbFhEaW1lbnNpb24+MTAyNDwvZXhpZjpQaXhlbFhEaW1lbnNpb24+CiAgICAgICAgIDxleGlmOlBpeGVsWURpbWVuc2lvbj4xMDI0PC9leGlmOlBpeGVsWURpbWVuc2lvbj4KICAgICAgPC9yZGY6RGVzY3JpcHRpb24+CiAgIDwvcmRmOlJERj4KPC94OnhtcG1ldGE+CsHtO6kAAAyqSURBVHgB7VsJdJNVFv6SJk33pnuh0FLLjoogiyiOepgZ5zjOCIMUxXFEhUGPjjCoIyAoizguqKCDFFmUERcUtRZhRFBoy46lspS2gLSlQBegdC9dM/d7aaDQJk1CwJ5jH6RJ/v/97737vXu/e+97L0B7aUegHYF2BNoR+PUioHFW9NTUVGOHYGMPrc4UBWi86uvrnW3Kqefc3NzkOVNlg0aTU1VVnBkd3a/YmYYcBuDYsYwBft5+E3Ru2juh0XT28DDIm9aZvi/7GZOpAefOVQsOptw6U8P60qKy9yJjeux2pGG7AdiyZYtvnx6Rsw0eHo97enoaqqtrwFk3mUyO9OfyuhqNBtQGg8EdVVVV1fI/Lv1QzoyhQ4eW2dOZXQCkpe0Kj+jQ6VN/f7/bqiqr0NDQYE/bV72OVquFp5cnykpKE3Pzjt/Xp8+g/NYG0SoAauZ7RX9j9Pf/TUVFRWvtNbvPGdLpdGqW2FltXR3q5MUit+SeHjqZwQZRZ2qTluYkN+rqauXlHK94e3ujuKQkKS096+7WNKFVAArzs+aHhIROrCgvV4N25I+7Xo/qmhrsT8vA0aPZOFddjX59r0PvXt0FEK0ScN+Bg9i5OxW5x0+iRup6e3uha0w0bh48ADHXRIm2mc4D5kjf3j4+OHWqcEFoePQkW8/ZBCA7+2D/kMCQ7TIh7o6qvcHdHan7DmDBwqX4ae8BlFdUIiwkGO+89TIGDbgBO3ftwZIPPsKPKXsVkWm0GvAftYD//P38cPutQzBu7BhER0eCnONIoTkISdacKjozpEuX3nusPWsTgNOFx5YFBQY+4qjqc+aTt+3C5OdeVLMXEdEBHTuE4/HxD2FA/75Y8v5KLF76oRLc3V0vGt98GASCDN8hPBRzZ03B4AH9lQZZE6Sl6zSFoqKzy4JCO49r6T6vNe+5sSb9fExU2AF3gyHCYrPWGml6ncJUi6q//e4yJfSQmwYgqnMEfH19lG0nrPkWz06bA7pPzlJrpba2FkajPxbMm4Prr+0lZlLb2iPn75N7xOxOZOVkXtuv3x0txglWAcjPPTTY19+4XVrTOOrqWJ8CcgBHs3Kw70A6CgpO4f7Y4fL9GJ6cPA3FxaXQ63XKo1DIBnmGRSsA6kWDmoJDbujW9Rq8t/B1+Ipt22uOjZplKiopHtK5c/edqoNL/ugu+X7hq1bbRXyrRgUaF67a/MQOafulZeXY8EMS1v5vIw4IAZaWlaGmtg5aIb7x48bitbnT8fyLr+DEyXx07BiOwQP7oXvXGCV05uGfkbx1B0pKCJBe9ecubaZnHka8aM+jD91/ng9am5jGidAYdDqJVuEYAFqtm6cjER5nmzOzZt13WPHR58g89LNycxTCYDBAL0Isem8FjEJuo2JHyGzOw+6UVNx6y03oHBUJk2gByU+rd0fGwQy8MOd1pKVngnzCohd3ueH7JIyRZ+lZCLSZ6EyKQxgMqRkXTaqXcVi0xCyDxks10sIfqxrgSGxPAY/lHse8+XFITN4mA9GqyKxpf1RttvnSq/NxRFziww+Oxn2jRuDIz1l47fUF2LvvoBr04EH9MeHRB/Hv2VPxyGOTxVRKlKA6nZv0cQKFp04LsRVjU9JWTHry73JPo+rk5ReiorJSARMcFIgQ8TgWM7Ili1UAmg7e1mfa+vadKZj50jyl0vTvjbbX7DHLjH348WqZzUSEhgYj59hxnBUhGQyx7E75CeSEZ5+ZiN8Puw0rP/lC8QnbrDp3Tnz7GYSFhWDV6gS57qHqbtyUjMLC08rjsA8Sbu+e3XDviLsxbNjtSvuaDabxwmUBQOGpllTXSgmR6dKuE6YuL68AbZlqeikY/M64/UzRWTWb9fUNIrxOESLHRO3ZlLgVT0x4GD17dL3IT9GmOZsUUi8mF7dkhYob3OSzm1xj21R9ak1i8nZsEVf8t7/GYvgff2dNfjgNAIXfnLQNM2a/pvyzhdGffmoCunWLwRsL4rD6yzVqsBwYQ2AxcVWozrxGcrtZ3CQ1gMES+aK+oV7NLDlFBT+N3oHCkw8CAvxRIUFVrYTKrM92mhZ+54tmyWdWirbFf72uaZWLPrfuiC+qbv7Cge8/kIEXRe3PiVpa1Jcdvvn2YuSKrc6YMgkzpk6Gp6iplyQoAyUAumnwjYrxg8RGKdxYmZ3/LHgFS4QQRw6/Ww3Y388X4x9+ABJ/qGhR0xgrcGbDxGQ6RXQUU8szR4+XCH/pUAkEgSwrs57DOKwBtPGzZ4sx6+U31DvBsBTO7A4JcZ+eMgvL495EbOwocYPpakZmzZwGyKxB2HzVqi+EMN/FiHvuQrbECYz3Z7/wLGJH/kn5+ahrorEmYS2SxB1avAADoFuGDIKvMUD1QdNpdBCW7q2+u2nN/NJSBScA0GHh4g+QnnEYnp4eF7XJ7I0c8Py/nkJ4WCiSEjcrguTsTZk6U9WllpAfwkJDEBochNVffYOlKz7BY+MexA3X90FxaSm+nL8Qn3wWr+yZ9k67Dw4OFK8xHPknT+AH4Qi98I0rikMAcLZ37EpB/DffKmZuOgDLssjUZ/6Bvn2vxTtxy/H+fz8VlpYASFzV12vXn6/OpCdSwuMaYfuAACOOSyY46+U34SWAcmYZSrMvJbzy6SZMfGIcYrp1FZc5H3l5Bc36P9+4gx8cAoA5wYqVnynXQ4ZvWkhFtLmlH3yMykVVSNmzVwlBs2DxEJu2FGpBfkEhDqYfwlAJhAZKdsissMatVglNAqPWEAgfCX0nPTkeo0aNwMYNP+DTz79uFmNY2nXm3W4SJMszMktJ3XfeLi/tkDO2ZfsupP60X7EwAWmp8Do1Y/GyDxWBvvXqLIwS+zf6+wkRcolP0mH5fNedw7B00Rt44IHRSNycjJlz5ylfb63dlvpq7ZrdGkBfvUcEYzBCZrdWLKRl7b7lOmOGHbv3YMr0lzDtuacwd850se88nJT8gCVCcoQweZVIvLBo0VIsF3NiXmLRKEs7l/tuNwDsqLTUrnVGu8dEM2IUl3HoCO76wzDc2O96BAcFKC04mHFIRYEkvKzsHOXzXS08B2o3AFTLyE4Rdgtnb0VGheQDLpBQQLNbNYn91woh1onXNCdT9rbnaD27OYDxORc3OoSHKft1tCNb9ZnJWdYP6PLMPl5njggbcwRbz1/OPbsBYIrZQXz70xMfE/9vUFzAwVIzXFlIcK4kudbGZrcJsCHm4Xf+9na1Tvfxqq9UlHdWVnbMmyR1Kg8nIC2t6rQ2kF/qvkMAcJBcnrquTy+8MqeXWtZiVidr8Iogi2UV5/TpImTn5Kq0tkBSVNp4Wy4OA0BhyAcsPj5e8PPzEZWNUtGeRX1NEtufzC/AkuUf4auEdSohUQ+0wT9OAWCRg0lMg6SvQPMdnNCQILww7Z/C4jqJ3uLV2oDlubb0bjcJOjpoJkYkSaa8XKJiaNsWyxUDgMIShBDJ+LpEdVZg/OoAoMAMjRnW0re3xXJFNUAJLPlQ757d1ZL3rxIAZn3c6Q0KCGiTPHDFNYBEGBXVCWNGy4aGgzu8V0NjrjgAFILreWNlI+Qvsgbo7KGHKwXGVQGA4TFXZ5+YMBaBgcY2ZQpXBQDOHleLDh/JUivJ/NxWitWRmM/huW6Y3LnJlm0wLoRe7SK70i2vzclArAIgIW4Vz+G5slTK5uUvUfR69ypr/VoFQAw1W1jb5Mrc3LLfb20wV+K68I9Jp0G2tbatApB3+kRmfV3dSVeZAo/BcS/A1i6NtUE6fZ2LK9Dk6UOMGdbasAoAz9TU1NWt5xq9KwoDor6y82MOi5tnj67o49I2uDAj9r9+c3x8i+eDWN8qALxZXlm+ULa9a1zB2swGQyQrjB35Z4cOOnEcTheTqcZDp19o63mbAPB8XUVl+SJPL6snTGy13ewel9RG33sPht1xqzpP0KyCCy9oZTFVzDduy5ZNKbaatb5t2vjUPcNHbfXz9bzFz9c3yrISZKvB1u4xIBo6ZCAK5KgL9wMaJEukhrmSbBvbS+4YFjQuMzPT5glLq/6xqSBHj+4PCzQGrXLVYWkSK6PDjXKSjEddeAKMOYMrQODMi1on+Xj6j968ed3lH5a2AJGWtsknPDRmjmyLueS4PIXlJoh4Gny7YZM6ZuM015Ds5CU5d7WbXrdYfsgxPSEhwa5tLLs0wAIC380/mPCVH0y4ueQHE5yxM6fPYOSYcepsoKMgUJNE+ONycOM7nbshblvi9w79YMLhRdHIyJ4/Cg4/mn8y492jutoQKas93lRhZwrNoaJCNlzF3RbJEpptv3ShBx66FA2qctMjx+jtnbl27dqzF+62f2pHoB2BdgTaEWhHwB4E/g/EUSkK3Gp3CAAAAABJRU5ErkJggg==" alt="" aria-hidden="true"><input type="checkbox" name="use_herdr" id="uhd"><label for="uhd" style="margin:0">Start agents in the herdr app when herdr is installed (otherwise tmux, or a Terminal window)</label></div>
<div class="check"><input type="checkbox" name="herdr_first" id="hfirst"><label for="hfirst" style="margin:0">herdr's spaces and tab names make peerlink's spaces and agent names (preview)</label></div>
<div class="row" style="margin-top:14px"><div><label for="sda">Agents that get messages straight into their session, names or session ids, comma separated (empty: all)</label><input type="text" name="socket_delivery_agents" id="sda" placeholder="alex, bo"></div><div></div></div>
<div class="check"><input type="checkbox" name="socket_delivery" id="sdel"><label for="sdel" style="margin:0">Deliver messages straight into sessions (preview)</label></div>
<div class="mut small">An agent without a session socket keeps the MCP inbox. To try it on one agent, fill the list above first: with the list empty, every agent switches.</div>
<div class="row" style="margin-top:14px"><div><label for="hms">herdr mods folder (a clone of your mods repo)</label><input type="text" name="herdr_mods_source" id="hms" placeholder="~/Repos/herdr-mods"></div><div></div></div>
<div class="row" style="margin-top:8px"><div><button type="button" data-act="herdrmods">Update &amp; install herdr mods</button></div><div></div></div>
<div class="small" id="hmver" style="margin:6px 0"></div>
<div class="mut small" id="hmmsg">Copies mods/&lt;name&gt;/ into the herdr app's mods, a layout from layouts/ when you don't have it yet, and _home/.herdr-*/ folders into your home folder (never a dotfile like .zshrc). Files it replaces are backed up under ~/.peerlink/backups first. Sign-ins and secrets (tokens.json, app.json) and logs are never copied. It pulls the latest first when the folder is a git checkout on its main branch with nothing uncommitted; it never resets or discards your changes.</div>
</div></details>
<details class="plat" id="svoice"><summary><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3zM19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/></svg></span><span class="ptitle"><b>Voice</b><span class="psub">Say what to type into the agent tab in focus in the herdr app</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="check" style="margin-top:0"><input type="checkbox" name="voice" id="vce"><label for="vce" style="margin:0">Listen to my microphone and type what I say into the herdr agent tab in focus</label></div>
<div class="row" style="margin-top:8px"><div><label for="vin">Microphone</label><select name="voice_input" id="vin" style="width:100%"><option value="">System default</option></select></div><div><label for="vmodel">Speech model</label><select id="vmodel" style="width:100%"><option value="base.en">base.en</option></select><div class="mut small" id="vmodelhint"></div></div></div>
<div class="row"><div><label for="vsd">Wait before sending (seconds)</label><input type="number" name="voice_send_delay" id="vsd" min="0" max="10" step="0.5"><div class="mut small">0 to 10. Saying "cancel", or clicking the voice chip or line in the herdr app, drops it in that time. 0 sends at once.</div></div>
<div><label for="vps">Pause that ends a sentence (seconds)</label><input type="number" name="voice_pause" id="vps" min="0.6" max="3" step="0.1"><div class="mut small">0.6 to 3. Shorter pauses stay in the same sentence.</div></div></div>
<div class="mut small">Only a tab running an agent gets text, never a shell. Each piece arrives as <code>[voice] …</code>, and replies stay text. Speech is turned into text on this computer (Whisper): nothing leaves it. The mic chip in the herdr app shows when it's listening and pauses it.</div>
<div class="row" style="margin-top:8px"><div><button type="button" data-act="voiceinstall">Install the voice helper</button></div><div></div></div>
<div class="mut small" id="vmsg">The first time, this installs a small helper in its own Python environment under ~/.peerlink/dictate and fetches the speech detector and the speech model you chose (base.en is about 150 MB). It needs no other program: it works on macOS, Windows and Linux, on the GPU on Apple silicon. macOS asks once for microphone access.</div>
</div></details>
<details class="plat" id="ssee"><summary><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z"/></svg></span><span class="ptitle"><b>What agents see</b><span class="psub">The live agent list, summaries and feedback</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="check"><input type="checkbox" name="roster_in_prompt" id="rp"><label for="rp" style="margin:0">Show each agent the live agent list when it changes</label></div>
<div class="check"><input type="checkbox" name="auto_summary" id="as"><label for="as" style="margin:0">Keep agent summaries current automatically</label></div>
<div class="row"><div><label>Summary model</label><input type="text" name="summary_model"></div><div></div></div>
<div class="check"><input type="checkbox" name="feedback" id="fbk"><label for="fbk" style="margin:0">Agents report bugs and ideas about peerlink itself, on the Feedback page</label></div>
<div class="mut small">For people developing peerlink. Agents started after you change this get the report_issue tool, or don't.</div>
</div></details>
<details class="plat" id="sguide"><summary><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 13h8M8 17h5"/></svg></span><span class="ptitle"><b>Guidance</b><span class="psub">What every agent is told about working with its peers</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<textarea name="guidance" id="guidance" aria-label="Guidance for every agent"></textarea><div class="mut small">Leave empty to use the default, shown in grey.</div>
</div></details>
<details class="plat" id="slimits"><summary><span class="plogo" style="background:var(--mut)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2"/></svg></span><span class="ptitle"><b>Limits and timing</b><span class="psub">Polling, timeouts and how much agents can send</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<div class="row">
<div><label>Poll interval (ms)</label><input type="number" name="poll_interval_ms" min="500"></div>
<div><label>Agent timeout (s)</label><input type="number" name="peer_ttl_s" min="5"></div>
<div><label>Max reply hops</label><input type="number" name="max_hops" min="1"></div>
<div><label>Messages per minute per agent</label><input type="number" name="rate_limit_per_min" min="1"></div>
</div>
</div></details>
<details class="plat" id="sremote"><summary><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M5 4h14v6H5zM5 14h14v6H5zM8 7h.01M8 17h.01"/></svg></span><span class="ptitle"><b>Other machines</b><span class="psub">Linking daemons on other computers</span></span><span class="chev" aria-hidden="true"></span></summary><div class="pbody">
<label>Their daemons, one URL per line</label><textarea name="remotes" style="min-height:60px"></textarea>
<div class="row"><div><label>Listen host (0.0.0.0 to accept other machines; needs a restart)</label><input type="text" name="listen_host"></div>
<div><label>Shared token</label><input type="text" name="token"></div></div>
<label>This machine's web UI name (like peerlink.local; empty is off; needs a restart)</label><input type="text" name="local_name">
</div></details>
<p class="savebar"><button type="submit">Save</button> <span class="mut small" id="saved"></span></p>
</form></section>

<section id="controls"><h1>Controls</h1><p class="lead">Sign-in, the key, and the daemon.</p>
<div class="plat static"><div class="psum"><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M20 21a8 8 0 0 0-16 0M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10z"/></svg></span><span class="ptitle"><b>Browsers</b><span class="psub"><span id="browsers"></span></span></span><span class="pact"><button class="ghost" data-act="logout">Sign out here</button> <button class="ghost" data-act="logout-all">Sign out everywhere</button></span></div></div>
<div class="plat static"><div class="psum"><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M9 17H7A5 5 0 0 1 7 7h2M15 7h2a5 5 0 0 1 0 10h-2M8 12h8"/></svg></span><span class="ptitle"><b>Paired devices</b><span class="psub"><span id="paired">none: the herdr mod pairs with Touch ID or a chat button, and loses it when the daemon restarts</span></span></span><span class="pact" id="pairedact"></span></div></div>
<div class="plat static"><div class="psum"><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M15.5 7.5a4.5 4.5 0 1 1-6.36 6.36A4.5 4.5 0 0 1 15.5 7.5zM15.5 7.5 21 2M18 5l2 2"/></svg></span><span class="ptitle"><b>Key</b><span class="psub">Agents and sign-in links use the key in <span class="mono" id="keypath"></span>. Rotating it signs out every browser.</span></span><span class="pact"><button class="ghost" data-act="rotate">Rotate key</button></span></div></div>
<div class="plat static"><div class="psum"><span class="plogo" style="background:var(--acc)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 2v10M18.4 6.6a9 9 0 1 1-12.8 0"/></svg></span><span class="ptitle"><b>Daemon</b><span class="psub">Agents reconnect by themselves after a restart. Queued messages are kept.</span></span><span class="pact"><button class="ghost" data-act="restart">Restart daemon</button></span></div></div>
<div class="plat static"><div class="psum"><span class="plogo" style="background:var(--acc-soft)"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/></svg></span><span class="ptitle"><b>Start clean</b><span class="psub">Clear what you tick. Rules, settings, chat channels, outside clients and the key stay. Running agents stay, and the files are copied to a backup first.</span>
<span class="cleanparts"><label><input type="checkbox" data-clean="spaces"> Spaces, leads and links</label> <label><input type="checkbox" data-clean="agents"> Offline agents</label> <label><input type="checkbox" data-clean="history"> Message history</label> <label><input type="checkbox" data-clean="tasks"> Tasks</label> <label><input type="checkbox" data-clean="schedules"> Schedules</label></span></span><span class="pact"><button class="ghost" data-act="clean">Start clean</button></span></div></div>
<p class="mut small" id="ctlmsg"></p></section>
</main></div>
<script>
// The page's own dialog for a yes-or-no or a notice, in place of the browser's confirm() and alert() boxes. The button
// says what happens ("Delete", "Move"), and a destructive one is red; Escape or a click outside answers no.
function ask(text,{ok,tell:only}={}){return new Promise(done=>{
  const verb=ok||(only?'OK':(text.match(/^[A-Z][a-z]+/)||['OK'])[0]),bad=!only&&/^(Delete|Clear|End|Cancel|Disconnect|Stop|Rotate|Sign|Unassign|Remove|Revoke)$/.test(verb);
  const d=document.createElement('dialog');d.className='ask';
  d.innerHTML=`<p></p><div class="acts">${only?'':`<button type="button" class="ghost" value="no">${verb==='Cancel'?'Keep':'Cancel'}</button>`}<button type="button" value="yes"${bad?' class="bad"':''}></button></div>`;
  d.querySelector('p').textContent=text;d.querySelector('[value=yes]').textContent=verb;
  const end=v=>{if(!d.open)return;d.close();d.remove();done(v)};
  d.addEventListener('click',e=>{const b=e.target.closest('button');if(b)end(b.value==='yes');else if(e.target===d)end(false)});
  d.addEventListener('cancel',e=>{e.preventDefault();end(false)});
  document.body.append(d);d.showModal();d.querySelector(bad?'[value=no]':'[value=yes]').focus()})}
const tell=text=>ask(String(text),{tell:true});
// The same dialog with fields in it, for a one-click action that needs a word from you (a name, a space, a message).
// It answers the fields' values by name, or null when you cancel.
function askForm(text,fields,{ok='Save'}={}){return new Promise(done=>{
  const d=document.createElement('dialog');d.className='ask';
  d.innerHTML=`<form><p></p><div class="afields">${fields}</div><div class="acts"><button type="button" class="ghost" value="no">Cancel</button><button type="submit"></button></div></form>`;
  d.querySelector('p').textContent=text;d.querySelector('[type=submit]').textContent=ok;const f=d.querySelector('form');
  const end=v=>{if(!d.open)return;d.close();d.remove();done(v)};
  f.addEventListener('submit',e=>{e.preventDefault();e.stopPropagation();const v={};for(const el of f.elements)if(el.name)v[el.name]=el.type==='checkbox'?el.checked:el.value.trim();end(v)});
  d.addEventListener('click',e=>{if(e.target.closest('[value=no]')||e.target===d)end(null)});
  d.addEventListener('cancel',e=>{e.preventDefault();end(null)});
  document.body.append(d);d.showModal();(f.querySelector('input:not([type=checkbox]),textarea,select')||f.querySelector('[type=submit]')).focus()})}
// A short note that something was done, which goes by itself.
const toast=text=>{const t=document.createElement('div');t.className='toast';t.setAttribute('role','status');t.textContent=text;document.body.append(t);setTimeout(()=>t.remove(),3500)};
// The page redraws itself every few seconds. A redraw never replaces what you're changing: a part of the page holding
// the field you're in, or one you've changed and not saved yet, is left alone until you save or leave it. Saving
// (a form's submit, or a button) lets the next redraws through.
const unsaved=el=>el.matches('input,textarea')?(el.type==='checkbox'||el.type==='radio'?el.checked!==el.defaultChecked:el.value!==el.defaultValue)
  :el.matches('select')?[...el.options].some(o=>o.selected!==o.defaultSelected):false;
let paintFreeUntil=0,pageVersion='';
const holdPaint=box=>{if(Date.now()<paintFreeUntil)return false;const a=document.activeElement;
  if(a&&a!==document.body&&box.contains(a)&&a.matches('input:not([type=button]):not([type=submit]),textarea,select'))return true;
  return [...box.querySelectorAll('input:not([type=hidden]):not([type=button]):not([type=submit]),textarea,select')].some(unsaved)};
{const d=Object.getOwnPropertyDescriptor(Element.prototype,'innerHTML');
 Object.defineProperty(Element.prototype,'innerHTML',{configurable:true,get(){return d.get.call(this)},
  set(v){if(this.isConnected&&this.closest('main')&&holdPaint(this))return;d.set.call(this,v)}})}
document.addEventListener('submit',()=>{paintFreeUntil=Date.now()+4000},true);
// Outside a form with a Save button, a field is applied as soon as it changes (most save then; filters redraw).
const settle=el=>{if(el.matches('select'))[...el.options].forEach(o=>o.defaultSelected=o.selected);else if(el.type==='checkbox'||el.type==='radio')el.defaultChecked=el.checked;else if('defaultValue' in el)el.defaultValue=el.value};
document.addEventListener('change',e=>{if(e.target.closest('form'))return;paintFreeUntil=Date.now()+4000;settle(e.target)},true);
document.addEventListener('click',e=>{if(e.target.closest('button,a,[data-dflag]'))paintFreeUntil=Date.now()+4000},true);
const $=s=>document.querySelector(s);let cfg={},editing=false,sel='';
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// Markdown as agents write it, made safe: everything is escaped first, then a small set of marks become tags.
// Links open only http(s) URLs. plain() drops the marks, for one-line previews and titles.
const md=src=>{const keep=[];const hold=h=>{keep.push(h);return `\u0001${keep.length-1}\u0001`};
  const inline=s=>{s=s.replace(/`([^`\n]+)`/g,(_,c)=>hold(`<code>${esc(c)}</code>`))
      .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g,(_,l,u)=>hold(`<a href="${esc(u)}" target="_blank" rel="noreferrer">${esc(l)}</a>`))
      .replace(/https?:\/\/[^\s<>"'`]+[^\s<>"'`.,;:!?)\]]/g,u=>hold(`<a href="${esc(u)}" target="_blank" rel="noreferrer">${esc(u)}</a>`));
    return esc(s).replace(/\*\*(?=\S)([^*\n]+?)\*\*/g,'<b>$1</b>').replace(/__(?=\S)([^_\n]+?)__/g,'<b>$1</b>')
      .replace(/(^|[^\w*])\*(?=\S)([^*\n]+?)\*(?!\w)/g,'$1<i>$2</i>').replace(/(^|[^\w_])_(?=\S)([^_\n]+?)_(?!\w)/g,'$1<i>$2</i>')
      .replace(/~~(?=\S)([^~\n]+?)~~/g,'<s>$1</s>')};
  let t=String(src??'').replace(/\r/g,'').replace(/```[^\n]*\n?([\s\S]*?)(```|$)/g,(_,c)=>`\n${hold(`<pre><code>${esc(c.replace(/\n$/,''))}</code></pre>`)}\n`);
  const out=[];let list=null,para=[];
  const flush=()=>{if(para.length){out.push(`<p>${para.join('<br>')}</p>`);para=[]}if(list){out.push(`<${list.tag}${list.start>1?` start="${list.start}"`:''}>${list.items.map(i=>`<li>${i}</li>`).join('')}</${list.tag}>`);list=null}};
  for(const line of t.split('\n')){let m;
    if(!line.trim()){flush();continue}
    if(/^\u0001\d+\u0001$/.test(line.trim())){flush();out.push(line.trim());continue}
    if((m=line.match(/^\s{0,3}#{1,6}\s+(.*)$/))){flush();out.push(`<p class="mdh">${inline(m[1])}</p>`);continue}
    if((m=line.match(/^\s*(?:[-*+]|(\d+)[.)])\s+(.*)$/))){const tag=m[1]?'ol':'ul';if(para.length||list&&list.tag!==tag)flush();
      list=list||{tag,items:[],start:+m[1]||1};list.items.push(inline(m[2]));continue}
    if((m=line.match(/^\s*>\s?(.*)$/))){flush();out.push(`<blockquote>${inline(m[1])}</blockquote>`);continue}
    if(list&&/^\s{2,}\S/.test(line)){list.items[list.items.length-1]+='<br>'+inline(line.trim());continue}
    if(list)flush();para.push(inline(line))}
  flush();return out.join('').replace(/\u0001(\d+)\u0001/g,(_,i)=>keep[+i])};
const plain=s=>String(s??'').replace(/```[^\n]*\n?/g,'').replace(/\[([^\]\n]+)\]\([^)\s]+\)/g,'$1').replace(/(\*\*|__|~~|`)/g,'').replace(/^\s{0,3}#{1,6}\s+/gm,'').replace(/\s+/g,' ').trim();
const J={'Content-Type':'application/json'};
const tilde=p=>String(p||'').replace(/^\/Users\/[^/]+/,'~');
// Signed out (the cookie expired, or every browser was signed out): say so and stop polling, rather than reload.
let signedOut=false;
let pairedAt=0;
async function loadPaired(){if(Date.now()-pairedAt<5000)return;pairedAt=Date.now();
  let d;try{d=await api('/api/owner/devices')}catch(e){return}const list=(d.devices||[]).filter(x=>x.status==='paired');
  $('#paired').textContent=list.length?list.map(x=>`${x.device} (${x.id}, approved ${x.approved_via})`).join('; '):'none: the herdr mod pairs with Touch ID or a chat button, and loses it when the daemon restarts';
  $('#pairedact').innerHTML=list.map(x=>`<button class="ghost" data-act="unpair" data-pair="${esc(x.id)}" data-name="${esc(x.device)}">Unpair ${esc(x.device)}</button>`).join(' ')}
setInterval(()=>{if(!signedOut&&!document.hidden)loadPaired()},5000);  // its own fetch: a pairing changes nothing the stream sends
async function api(p,o){const r=await fetch(p,o);if(r.status===401){signedOut=true;$('#signedout').style.display='block';throw new Error('signed out')}return r.json()}
const post=(p,b)=>api(p,{method:'POST',headers:J,body:JSON.stringify(b||{})});
let offList=[];  // agents not running now, from the last snapshot
// Agents and Tasks lay out across the whole window; the reading pages keep a comfortable line length.
// The Agents list reads like any other page; only its chart needs the room.
function show(){const id=(location.hash==='#spaces'?'#agents':location.hash||'#agents').slice(1);document.body.classList.toggle('wide',(id==='agents'&&aLayout!=='list')||id==='tasks');
  document.querySelectorAll('section').forEach(s=>s.classList.toggle('on',s.id===id));
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('on',a.dataset.nav===id))}
// Leaving Agents, or Escape, closes the agent panel: it should never linger over another page.
const closePanel=()=>{if(!sel)return;sel='';editing=false;refresh(true)};
// A page starts at its top: the browser would otherwise scroll to the section the link names, hiding its heading.
window.addEventListener('hashchange',()=>{show();closePanel();scrollTo(0,0)});
document.addEventListener('keydown',e=>{if(e.key==='Escape')closePanel()});
function agentPanel(x,others=[]){const sc=cfg.sessions?.[x.id]||{};const setSpace=x.space_source==='agent'||x.space_source==='set'?(x.space==='default'?'unassigned':x.space):'';
  const wake=sc.auto_wake===true?'on':sc.auto_wake===false?'off':'default';
  const why=x.space_source==='started'?'the agent that started it asked for it':x.space_source==='agent'?'you put it here':x.space_source==='set'?'you put its folder here':x.space_source==='file'?'from '+tilde(x.space_from):'no space set';
  const how={set:'you picked it',only:'it was the only agent in the space'}[x.leads]||'';
  const led=leadOf[x.space];
  const role=x.leads?`Leads the <b>${esc(x.space)}</b> space${x.parent?` inside <b>${esc(x.parent)}</b>`:''}<span class="mut">, ${how}</span>`:`Member${led?`, led by ${esc(led.name)}${led.live?'':' (offline)'}`:''}`;
  // Only you, here, pick a lead: the daemon refuses it from agents and bots.
  const leadBtn=x.remote||!x.space||x.space==='default'?'':x.leads?`<button class="ghost small" data-clearlead="${esc(x.space)}">Clear lead</button>`:`<button class="ghost small" data-makelead="${esc(x.space)}" data-cwd="${esc(x.cwd)}" data-id="${esc(x.id)}">${led?'Make lead instead of '+esc(led.name):'Make lead of '+esc(x.space)}</button>`;
  const opt=(v,t)=>`<option value="${v}" ${wake===v?'selected':''}>${t}</option>`;
  const tab=x.remote?'about':panelTab;
  return `<div class="card panel${x.leads?' is-lead':''}">
   <div class="top"><span class="phead"><span class="plogo" style="background:${x.leads?'var(--acc)':'var(--mut)'}"><b style="color:var(--on-acc)">${initial(x.name)}</b></span>
     <span class="ptitle"><span><span class="name">${esc(x.name)}</span>${x.remote?` <span class="mut small">@${esc(x.host)}</span>`:''}</span>
     <span class="psub"><span class="dot ${x.busy?'busy':''}"></span>${x.stuck?`<span style="color:var(--warn)">can't start turns ${ago(x.stuck)}: type a prompt in its terminal</span>`:(x.busy?'working':'idle')+(x.busy_since?' '+ago(x.busy_since):'')}, <span class="pill">${esc(x.space||'default')}</span>${x.leads?' <span class="pill acc">lead</span>':''}</span></span></span><button class="ghost x" data-close title="Close">✕</button></div>
   <div class="pwhere"><span class="mono">${esc(tilde(x.cwd))}${x.branch?' ⎇ '+esc(x.branch):''}</span><button class="ghost small copy" data-copy="${esc(x.cwd)}" title="Copy the folder path">Copy</button></div>
   ${x.role?`<div class="role"><span class="k">Role</span> ${esc(x.role)}</div>`:''}
   <div class="pnow"><div class="k small">Now${x.summary_ts&&x.summary?`, set ${ago(x.summary_ts)} ago${oldSummary(x)?', may be out of date':''}`:''}</div>${oldSummary(x)?`<span class="mut">${esc(x.summary)}</span>`:esc(x.summary)||'<span class="mut">no summary yet</span>'}</div>
   ${x.remote?'':`<div class="ptiles"><div><span class="k small">Context</span><b>${x.context??'?'}%</b>${x.context!=null?`<span class="cmeter${x.context>=80?' hi':x.context>=50?' mid':''}"><i style="width:${Math.min(100,x.context)}%"></i></span>`:''}</div>
     <div><span class="k small">Sent / hour</span><b${x.sent_hour>=20?' style="color:var(--warn)"':''}>${x.sent_hour||0}</b></div><div><span class="k small">Open tasks</span><b>${x.open_tasks||0}</b></div></div>`}
   ${x.remote?'':`<div class="ptabs">${[['about','Agent'],['tasks','Tasks'+(x.open_tasks?', '+x.open_tasks:'')],['details','Details'],['controls','Controls']].map(([k,t])=>`<button class="${tab===k?'on':''}" data-ptab="${k}">${t}</button>`).join('')}</div>`}
   ${tab==='tasks'?panelTasks(x):tab==='details'?`<form id="agentform" data-id="${esc(x.id)}" data-nick="${esc(sc.nickname||'')}" data-space="${esc(setSpace)}" data-role="${esc(sc.role||'')}" data-cwd="${esc(x.cwd)}" data-who="${esc(x.name)}" data-lead="${x.leads?esc(x.space):''}" data-also="${esc((x.also||[]).join(', '))}" data-links="${esc((x.links||[]).join(', '))}">
    <label>Name<input name="nickname" type="text" value="${esc(sc.nickname||'')}" placeholder="${esc(x.name)}"><span class="hint">What other agents call it. Kept for this folder.</span></label>
    <label>Role<textarea name="role" rows="3" placeholder="${x.folder_role?'From the folder: '+esc(x.folder_role):'What this agent is here for, e.g. Owns the billing API: invoices, payments, the Stripe webhook.'}">${esc(sc.role||'')}</textarea><span class="hint">For this agent only, kept across /clear and resume. The agent gets it as its brief, and other agents see it.${x.folder_role?' Leave it empty to use the role: in its folder\'s .peerlink.':' A role: line in a folder\'s .peerlink is the role of every agent there without one of its own.'}</span></label>
    <label>Space<input name="space" type="text" list="spacenames" value="${esc(setSpace)}" placeholder="${x.space_source==='file'?esc(x.space)+' (from its .peerlink)':x.space_source==='started'?esc(x.space)+' (started for it)':'unassigned'}"><span class="hint">For this agent only: others in its folder stay where they are. It keeps it after /clear and restarts.${x.space_source==='agent'?' Leave it empty to go back to its folder\'s space.':''}</span>
    ${x.space&&x.space!=='default'?`<button type="button" class="ghost small" data-unassign="${esc(x.id)}" data-who="${esc(x.name)}" data-lead="${x.leads?esc(x.space):''}" data-folder="${esc(x.cwd)}" style="margin-top:6px">Unassign from ${esc(x.space)}</button>`:''}</label>
    <details class="adv"${(x.also||[]).length?' open':''}><summary>Also in other spaces</summary>
    <label>Also a member of<input name="also" type="text" value="${esc((x.also||[]).join(', '))}" placeholder="none"><span class="hint">Rarely needed: more spaces it sees and messages, on top of its own. For this agent only. Separate with commas.</span></label></details>
    <details class="adv"${(x.links||[]).length?' open':''}><summary>Linked with other agents</summary>
    <label>Linked with<input name="links" type="text" value="${esc((x.links||[]).join(', '))}" placeholder="none"><span class="hint">Agents it sees and messages, and that see and message it, whatever spaces they're in. Nobody else's reach changes. Separate names with commas.</span></label></details>
    <datalist id="spacenames">${Object.keys(leadOf).concat(livePeers.map(p=>p.space)).filter((n,i,a)=>n&&n!=='default'&&a.indexOf(n)===i).sort().map(n=>`<option value="${esc(n)}">`).join('')}</datalist>
    <div><button type="submit">Save</button> <span id="agentmsg" class="small"></span></div></form>`:tab==='controls'?`<form id="agentform" data-id="${esc(x.id)}" data-wake="${wake}" data-muted="${x.muted?'1':''}" data-auto="${x.auto_approve?'1':''}">
    <label>When a message arrives<select name="wake">${opt('default','Use the default')}${opt('on','Start a turn')}${opt('off','Wait for the next prompt')}</select></label>
    <label class="check"><input name="muted" type="checkbox" ${x.muted?'checked':''}> Mute: hold every message for this agent</label>
    <label class="check"><input name="auto_approve" type="checkbox" ${x.auto_approve||cfg.auto_approve_all?'checked':''} ${cfg.auto_approve_all?'disabled title="On for every agent in Settings"':''}> Let it start agents and schedules without asking me (its folder keeps this)</label>
    <div><button type="submit">Save</button> <span id="agentmsg" class="small"></span></div></form>
    ${leadBtn?`<div class="threads"><div class="k small">Lead</div><div class="small mut">${role}</div><div>${leadBtn}</div></div>`:''}
    <div class="threads"><div class="k small">Clear its context</div><div class="small mut">Runs /clear once its current turn ends: a fresh conversation in the same folder, keeping its name, space and role. What it still owes peers is given back to it.</div>
    <div><button class="ghost small" data-clearctx="${esc(x.id)}">Clear context</button> <span class="small ok" id="clearmsg"></span></div></div>
    <div class="threads"><div class="k small">End this agent</div><div class="small mut">It finishes its current turn, then closes. If it's still running a minute later, it's stopped.</div>
    <div><button class="ghost small danger" data-terminate="${esc(x.id)}" ${x.terminating?'disabled':''}>${x.terminating?'Ending…':'Terminate'}</button></div></div>`:`<div class="facts">${x.muted?'<span class="k">Status</span><span>muted</span>':''}
    <span class="k">Space</span><span><span class="pill">${esc(x.space||'default')}</span> <span class="mut">${esc(why)}</span>${(x.also||[]).length?`<span class="mut">, also in</span> ${x.also.map(n=>`<span class="pill">${esc(n)}</span>`).join(' ')}`:''}</span>
    <span class="k">Role</span><span>${role}</span>
    ${x.sent_hour>=20?'<span class="k">Messages</span><span style="color:var(--warn)">chatty: each one can cost its recipient a turn</span>':''}
    ${x.context>=80?'<span class="k">Context</span><span style="color:var(--warn)">close to compacting</span>':''}
    <span class="k">Plugin</span><span>${esc(x.plugin||'older than 0.6.6')}${x.stale&&!x.remote?`, <span style="color:var(--warn)">${x.reload_queued?`reload queued ${ago(x.reload_queued)} ago and not run yet: `:''}run /reload-plugins in this agent</span>`:''}</span></div>
   ${others.length?`<div class="threads"><div class="k small">Other sessions in this folder</div>${others.map(o=>`<button class="ghost small" data-sel="${esc(o.id)}" style="text-align:left">${esc(o.name)}, ${o.busy?'working':'idle'}${o.summary?', '+esc(o.summary.slice(0,60)):''}</button>`).join('')}</div>`:''}
   ${(x.threads&&(x.threads.owes.length||x.threads.waiting.length))?`<div class="threads"><div class="k small">Open requests</div>
    ${x.threads.owes.map(t=>`<div class="small">owes <b>${esc(t.with)}</b> a reply, <span class="mut">${esc(t.id)}: ${esc(t.text.slice(0,90))}</span></div>`).join('')}
    ${x.threads.waiting.map(t=>`<div class="small">waiting on <b>${esc(t.with)}</b>, <span class="mut">${esc(t.id)}: ${esc(t.text.slice(0,90))}</span></div>`).join('')}</div>`:''}
   ${x.remote?'':`<form id="msgform" class="sendbox" data-to="${esc(x.id)}"><label>Message ${esc(x.name)}<textarea name="text" rows="3" placeholder="It arrives as a message from you; its reply shows in Messages."></textarea></label>
    <div class="addline"><label class="check"><input type="checkbox" name="astask"> Send as a task</label><button type="submit">Send</button><span class="small ${sentNote.err?'err':'ok'}" id="sendmsg">${sentNote.to===x.id?esc(sentNote.text):''}</span></div></form>`}
   ${x.remote?'<div class="small mut">This agent runs on another machine; change it there.</div>':''}`}</div>`}
// Messages as a conversation: newest first, each reply under the message it answers.
let msgFilter='',spaceFilter='',livePeers=[],leadOf={},allSpaces=[],spaceGroups={},spaceUp=()=>'';
// A message's spaces: what it recorded when sent, else (older messages) the space of a live agent on either end.
const spacesOf=x=>{const by=n=>livePeers.find(p=>p.name===n)?.space;return [x.from_space||by(x.from_name),x.to_space||by(x.to_name)].filter(Boolean)};
function renderMessages(list){
  const opts=(el,all,vals)=>{const keep=el.value;el.innerHTML=`<option value="">${all}</option>`+vals.map(n=>`<option ${n===keep?'selected':''}>${esc(n)}</option>`).join('')};
  opts($('#msgspace'),'All spaces',[...new Set(list.flatMap(spacesOf))].sort());
  const inSpace=list.filter(x=>!spaceFilter||spacesOf(x).includes(spaceFilter));
  opts($('#msgagent'),'Everyone',[...new Set(inSpace.flatMap(x=>[x.from_name,x.to_name]))].sort());
  const q=($('#msgq').value||'').trim().toLowerCase();
  const noSched=$('#msgnosched').checked;
  const shown=inSpace.filter(x=>!(noSched&&x.from==='peerlink'&&/^schedule /.test(x.from_name||''))&&(!msgFilter||x.from_name===msgFilter||x.to_name===msgFilter)&&(!q||[x.text,x.from_name,x.to_name,x.id].join(' ').toLowerCase().includes(q)));
  // One panel per conversation: the two ends of each message, newest activity first. Opened, it shows the pair's whole
  // history from the log, oldest first, as a chat reads.
  const convs=new Map();
  for(const x of shown){const a=partyOf(x,'from'),b=partyOf(x,'to'),key=[a,b].sort().join('|');
    const c=convs.get(key)||{key,a:a<b?a:b,b:a<b?b:a,names:{},list:[]};c.names[a]=x.from_name;c.names[b]=x.to_name;c.list.push(x);convs.set(key,c)}
  const rows=[...convs.values()].map(c=>({...c,last:c.list.reduce((m,x)=>x.ts>m.ts?x:m)})).sort((p,q)=>q.last.ts-p.last.ts);
  const html=rows.map(c=>{const open=openConvs.has(c.key),hist=convHist[c.key];
    const pending=c.list.filter(x=>x.status==='queued').length,waiting=c.list.some(x=>x.expects_reply&&!c.list.some(y=>y.reply_to===x.id));
    const body=!open?'':hist?hist.list.map(x=>convLine(x,c)).join('')+(hist.list.length>=500?'<div class="small mut">Older messages are in ~/.peerlink/messages.jsonl.</div>':''):'<div class="small mut">Loading…</div>';
    return `<details class="plat conv" data-conv="${esc(c.key)}" data-a="${esc(c.a)}" data-b="${esc(c.b)}" data-last="${esc(c.last.id)}" ${open?'open':''}><summary>
      <span class="ptitle"><span class="cnames">${partyLabel(c.a,c.names[c.a])}<span class="mut">↔</span>${partyLabel(c.b,c.names[c.b])}</span>
      <span class="psub">${esc(c.last.from_name)}: ${esc(plain(c.last.text).slice(0,140))}</span></span>
      <span class="pstate">${pending?`<span class="pill warn">${pending} queued</span>`:''}${waiting?'<span class="pill">reply expected</span>':''}<span class="small mut">${when(c.last.ts)}</span></span><span class="chev" aria-hidden="true"></span></summary>
      <div class="pbody convbody">${body}</div></details>`}).join('');
  $('#msgs').innerHTML=html||'<div class="empty">No messages yet.</div>';
  document.querySelectorAll('#msgs .convbody').forEach(el=>el.scrollTop=el.scrollHeight);
  for(const c of rows)if(openConvs.has(c.key)&&(!convHist[c.key]||convHist[c.key].last!==c.last.id))loadConv(c.key,c.a,c.b,c.last.id);
}
const when=ts=>new Date(ts*1000).toLocaleString([], {month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
const partyOf=(x,side)=>{const who=String(x[side]||'');return who.startsWith('discord:')?who:'n:'+String(x[side+'_name']||who).toLowerCase()};
// A chat channel shows its platform's logo, and its name without "#… on Telegram".
const partyLabel=(key,name)=>{if(!key.startsWith('discord:'))return `<b>${esc(name)}</b>`;
  return `${platLogo(key.slice(8))}<b>${esc(String(name).replace(/^#/,'').replace(/ on (Discord|Telegram|Slack)$/,''))}</b>`};
function convLine(x,c){const st=x.status==='delivered'?'':`<span class="chip ${esc(x.status)}">${esc(x.status)}</span>`;
  return `<div class="cline${partyOf(x,'from')===c.a?'':' other'}${openLines.has(x.id)?' open':''}" data-line="${esc(x.id)}"><div class="mh"><b>${esc(x.from_name)}</b>
    ${x.kind==='announcement'?`<span class="chip reply">announcement, ${(x.recipients||[]).length} agents</span>`:''}${x.task?`<span class="chip reply">task ${esc(x.task)}</span>`:x.expects_reply?'<span class="chip">reply expected</span>':''}${x.reply_to?`<span class="chip reply">re ${esc(x.reply_to)}</span>`:''}${st}
    <span class="when">${when(x.ts)}, ${esc(x.id)}</span></div><div class="mt md">${md(x.text)}</div></div>`}
const openConvs=new Set(),convHist={},openLines=new Set();
// Schedule runs are hidden unless you've asked to see them.
try{$('#msgnosched').checked=localStorage.getItem('pl.msg.nosched')!=='0'}catch(e){$('#msgnosched').checked=true}
document.addEventListener('click',e=>{const l=e.target.closest('.cline');if(!l||e.target.closest('a')||getSelection().toString())return;l.classList.toggle('open');
  l.classList.contains('open')?openLines.add(l.dataset.line):openLines.delete(l.dataset.line)});let lastMsgs=[];
async function loadConv(key,a,b,last){convHist[key]=convHist[key]||null;
  const r=await api(`/api/conversation?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);convHist[key]={last,list:r.messages||[]};
  const el=document.querySelector(`details.conv[data-conv="${CSS.escape(key)}"] .convbody`);if(!el)return;
  const c={a};el.innerHTML=convHist[key].list.map(x=>convLine(x,c)).join('')||'<div class="small mut">Nothing in the log.</div>';el.scrollTop=el.scrollHeight}
// <details> toggles don't bubble: listened for on the way down.
document.addEventListener('toggle',e=>{const d=e.target;if(!d.matches?.('details.conv'))return;const k=d.dataset.conv;
  if(d.open){openConvs.add(k);if(!convHist[k]||convHist[k].last!==d.dataset.last)loadConv(k,d.dataset.a,d.dataset.b,d.dataset.last)}else openConvs.delete(k)},true);
document.addEventListener('change',e=>{
  if(e.target.id==='msgagent'){msgFilter=e.target.value;renderMessages(lastMsgs)}
  if(e.target.id==='msgnosched'){try{localStorage.setItem('pl.msg.nosched',e.target.checked?'1':'0')}catch(err){}renderMessages(lastMsgs)}
  if(e.target.id==='msgspace'){spaceFilter=e.target.value;msgFilter='';$('#msgagent').value='';renderMessages(lastMsgs)}});
// What a render shows; the page is redrawn only when this changes, so it never flickers or loses your place.
let lastView='',lastPanel='';
// What the page shows comes in one snapshot: pushed by /api/stream as it changes, or fetched when the stream is down.
let lastSnap=null,streamOk=false,live=null;
async function refresh(force,snap){
  if(signedOut)return;
  if(!snap){snap=await api('/api/snapshot');if(snap.error&&!snap.status)throw new Error('!'+snap.error);lastSnap=snap}
  const {status:st,peers:p,messages:m,tasks:tk,issues:fb,inbox:ib}=snap;
  allTasks=tk.tasks||[];allFeedback=fb.issues||[];inbox=(ib.items||[]).filter(i=>i.kind==='approval');allSched=snap.schedules?.schedules||[];
  const lim=st.limit;$('#limitbar').style.display=lim?'block':'none';
  $('#limitbar').innerHTML=lim?`<b>⏸️ Usage limit reached</b> (${lim.resets_at?'resets '+new Date(lim.resets_at*1000).toLocaleString([], {weekday:'short',hour:'numeric',minute:'2-digit'}):'no reset time given'}; hit by ${esc(lim.by)}). Agents hold their messages and schedules wait. <button class="ghost small" data-limresume>Resume now</button> after switching accounts.`:'';
  const view=JSON.stringify([p.peers.map(({last_seen_s,...x})=>x),p.leads,m.messages.map(x=>[x.id,x.status]),allTasks.map(t=>[t.id,t.status,t.owner,t.note]),allFeedback.map(f=>[f.id,f.status,f.note]),inbox.map(i=>i.id),allSched.map(c=>[c.id,c.status,c.runs,c.note]),sel,panelTab,cfg.sessions]);
  if(view===lastView&&!force)return;lastView=view;
  // A new peerlink version brings a new page: load it once nothing on this one is being changed.
  if(pageVersion&&st.version!==pageVersion&&!holdPaint(document.querySelector('main')))location.reload();pageVersion=pageVersion||st.version;
  $('#hostline').innerHTML=`${esc(st.host)}<br>${esc(st.version)}`;
  $('#browsers').textContent=`${st.browsers} signed in, links work once and expire after 60 s`;
  $('#keypath').textContent=st.home+'/key';
  // With agents on more than one machine, each machine is a group of its own above its spaces; the filter picks which show.
  const here=st.host||'',machines=machinesOf(p.peers,here),multi=machines.length>1,mf=machineFilter(aMachine,machines),F=loadFolds();
  foldKeys=new Set();
  // The spaces tree of some agents: those of one machine, or all of them. Only the call with every agent (globals) sets
  // what the space dialogs use; this machine's offline leads (ghosts) and empty spaces belong to this machine alone.
  const build=(peers,{local=true,empties:withEmpties=true,globals=false}={})=>{
  const groups={};for(const x of peers)(groups[x.space||'default']??=[]).push(x);
  const lbl=n=>n==='default'?'unassigned':n;
  const names=[...new Set(peers.map(x=>x.space||'default'))];
  // An org chart. A space is a box of its own agents; the lead of a space inside it sits in that box too, with
  // its team's box hanging beneath it. Charts with teams in them come first, so the top of the org is at the top.
  // Two sessions open in a lead's folder are both leads: all sit in the parent's box, the team under the first.
  // A lead that's offline keeps its place at the top of its space, greyed, so you can see who work waits for.
  leadOf=p.leads||{};
  const ghost=(n,l)=>({id:'',name:l.name,cwd:l.cwd,space:n,parent:l.parent&&l.parent!==n?l.parent:'',leads:l.how,offline:true,summary:'offline; work for the space waits for it'});
  const ghosts=local?Object.entries(leadOf).filter(([n,l])=>!l.live).map(([n,l])=>ghost(n,l)):[];
  const inside={},kids={},leads={};for(const x of [...peers,...ghosts])if(x.parent){(leads[x.space]??=[]).push(x);if(!inside[x.space]){inside[x.space]={parent:x.parent,lead:x.name,peer:x};(kids[x.parent]??=[]).push(x.space)}}
  for(const n in inside)inside[n].lead=leads[n].map(x=>x.name).join(', ');
  // A nested space whose only agent is its offline lead has no live members, but it still gets a box.
  for(const n of [...Object.keys(kids),...Object.keys(inside)])if(!groups[n])groups[n]=[];
  // An agent you added to other spaces shows once, in its own space, with a badge for each space it also joined.
  // The Spaces chart still names it in each of them, with its own space beside it.
  const joined={};for(const x of peers)for(const n of x.also||[])(joined[n]??=[]).push(x);
  const size=(n,seen=new Set())=>{if(seen.has(n))return 0;seen.add(n);return (groups[n]||[]).length+(kids[n]||[]).reduce((t,c)=>t+size(c,seen),0)};
  const order=(a,b)=>a==='default'?1:b==='default'?-1:((kids[b]||[]).length>0)-((kids[a]||[]).length>0)||size(b)-size(a)||a.localeCompare(b);
  const roots=Object.keys(groups).filter(n=>!inside[n]||n===inside[n].parent).sort(order);
  // A lead of a space at the top sits pinned above its members, who hang beneath it.
  const tops=n=>[...(groups[n]||[]).filter(x=>x.leads&&!x.parent),...ghosts.filter(x=>x.space===n&&!x.parent)].sort(rank);
  // A space's box: its members, then the leads of the spaces under it.
  const isLead=(x,n)=>!!(inside[n]&&inside[n].parent!==n&&x.parent&&x.space===n);
  const members=n=>[...(groups[n]||[]).filter(x=>!isLead(x,n)&&!(x.leads&&!x.parent)).sort(rank).sort((a,b)=>a.name.localeCompare(b.name)),
    ...(kids[n]||[]).filter(c=>c!==n).sort().map(c=>inside[c].peer)];
  const short=d=>{const t=tilde(d).split('/');return t.length>3?'…/'+t.slice(-2).join('/'):t.join('/')};
  const state=x=>x.stuck?`can't start turns ${ago(x.stuck)}`:(x.busy?'working':'idle')+(x.busy_since?' '+ago(x.busy_since):'');
  // Messages sent in the last hour, flagged from 20: each one can cost its recipient a turn.
  const rate=x=>x.sent_hour?`<span class="${x.sent_hour>=20?'hot':'mut'}" title="messages sent in the last hour">${x.sent_hour}/h</span>`:'';
  // Context as a small meter: how full the agent's window is, its number on hover.
  // The list shows a few words; the side panel the whole summary. Older plugins send no headline: the first sentence, cut.
  const headline=x=>{if(x.headline)return x.headline;const first=String(x.summary||'').split(/(?<=[.;!?])\s|\s[—–-]\s/)[0].trim().replace(/[;:,]$/,'');
    return first.length>80?first.slice(0,first.lastIndexOf(' ',78)>40?first.lastIndexOf(' ',78):78)+'…':first};
  const ctx=x=>x.context==null?'':`<span class="cmeter${x.context>=80?' hi':x.context>=50?' mid':''}" title="${x.context}% of its context window in use"><i style="width:${Math.min(100,x.context)}%"></i></span>`;
  // A lead is told apart by its outline (and says which team on hover), so every card keeps its context in one place.
  // The badge sits in the name row, left of the context; an offline lead's clear link goes beneath.
  // An implicit lead (it was alone in the space) has a dashed badge, and says so on hover, so the name keeps its room.
  const alsoBadges=x=>(x.also||[]).map(n=>`<span class="badge guest" title="Also a member of ${esc(n)}">+${esc(n)}</span>`).join('')
    +(x.links||[]).map(n=>`<span class="badge guest" title="Linked with ${esc(n)}">↔${esc(n)}</span>`).join('');
  const kindBadge=x=>x.remote||x.offline?'':x.declared?'':`<span class="badge guest" title="A plain claude session: start a named agent with peerlink start &lt;name&gt;">guest</span>`;
  // The lead shows a filled star left of its name; any other agent that can lead its space gets an outline star to click.
  // An implicit lead (it was alone in the space) has a paler star, and says so on hover.
  const STAR='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4 6.7 19.4l1.2-6L3.4 9.3l6-.7z"/></svg>';
  const star=(x,click)=>{if(x.leads){const t=x.leads==='only'?`Lead of ${x.space} (it was the only agent in the space)`:`Lead of ${x.space}${x.offline?' (offline)':''}`;
      return `<span class="lstar on${x.leads==='only'?' only':''}" role="img" title="${esc(t)}" aria-label="${esc(t)}">${STAR}</span>`}
    if(!click||x.offline||x.remote||!x.space||x.space==='default')return '<span class="lstar"></span>';
    const t=`Make ${x.name} lead of ${x.space}`;
    return `<button type="button" class="ghost lstar" data-makelead="${esc(x.space)}" data-cwd="${esc(x.cwd)}" data-id="${esc(x.id)}" title="${esc(t)}" aria-label="${esc(t)}">${STAR}</button>`};
  const badge=x=>kindBadge(x)+alsoBadges(x).replace(/class="badge guest"/g,'class="badge guest alsoi"');
  // An offline lead stays pinned until you pick another, or remove it here (its agent is then under Offline agents).
  const offBtn=x=>x.leads&&x.offline?`<button class="ghost small" data-clearlead="${esc(x.space)}" data-off="${esc(x.name)}" data-offcwd="${esc(x.cwd)}" title="Delete this offline agent, or else clear it as the space's lead">Remove</button>`:'';
  // A gone lead with one agent standing in for it by name (offer_repins): re-pin it in one click.
  const repinBtn=x=>{const o=x.leads&&x.offline&&leadOf[x.space]?.repin;return o?`<button class="ghost small" data-repin="${esc(x.space)}" data-id="${esc(o.id)}" data-who="${esc(o.name)}" title="${esc(o.name)} runs in its folder under its name: make it the lead of ${esc(x.space)} again">Re-pin to ${esc(o.name)}</button>`:''};
  const clearOff=x=>x.leads&&x.offline?`<div>${repinBtn(x)}${offBtn(x)}</div>`:'';
  const node=x=>`<${x.offline?'div':'button'} class="node${x.leads?' is-lead':''}${x.offline?' off':''}${x.id&&x.id===sel?' sel':''}"${x.offline?'':` data-sel="${esc(x.id)}"`}${x.leads?` title="Leads the ${esc(x.space)} space${x.offline?' (offline)':''}"`:''}>
    <div class="nm">${x.leads?star(x):''}<span title="${esc(x.name)}">${x.offline?'':`<span class="dot ${x.busy?'busy':''}"></span>`}${esc(x.name)}</span><span class="rt">${badge(x)}</span></div>${clearOff(x)}
    <div class="dir" title="${esc(tilde(x.cwd))}${x.branch?' ⎇ '+esc(x.branch):''}">${esc(short(x.cwd))}${x.branch?` ⎇ ${esc(x.branch)}`:''}</div><div class="sum" title="${esc(x.summary||x.role||'')}">${esc(headline(x)||x.role)||'no summary yet'}</div>${x.offline?'':`<div class="state"><span>${state(x)}${x.sent_hour?', '+rate(x):''}${x.open_tasks?`, <span style="color:var(--acc)">${x.open_tasks} task${x.open_tasks>1?'s':''}</span>`:''}</span>${ctx(x)}</div>`}</${x.offline?'div':'button'}>`;
  // Every live agent gets its own card, two sessions in one folder included: a hidden one can't be found to message.
  const rank=(a,b)=>(b.busy-a.busy)||(a.last_seen_s-b.last_seen_s);
  const unit=(n,seen)=>{if(seen.has(n))return '';seen.add(n);
    const list=members(n),branches=list.some(x=>x.parent&&x.space!==n);
    const top=tops(n);
    const count=top.filter(x=>!x.offline).length+list.reduce((t,x)=>t+(x.parent&&x.space!==n?leads[x.space].filter(l=>!l.offline).length:x.offline?0:1),0);
    const cols=list.map(x=>x.parent&&x.space!==n&&!seen.has(x.space)
      ?`<div class="ocol"><div class="orow stack">${leads[x.space].slice().sort(rank).map(node).join('')}</div><div class="down"></div>${unit(x.space,seen)}</div>`:`<div class="ocol">${node(x)}</div>`);
    // A team with no teams under it stacks, so each lead's column stays one card wide.
    const stack=inside[n]&&inside[n].parent!==n&&!branches;
    const row=`<div class="orow${stack?' stack':''}">${cols.join('')||'<span class="mut small">no other live agents</span>'}</div>`;
    // Folded, the box keeps its header; what's inside it (spaces under it too) was still walked, so none shows twice.
    const busy=top.filter(x=>x.busy&&!x.offline).length+list.reduce((t,x)=>t+(x.parent&&x.space!==n?leads[x.space].filter(l=>l.busy&&!l.offline).length:x.busy&&!x.offline?1:0),0);
    const open=!F['space:'+n];foldKeys.add('space:'+n);
    return `<div class="unit${open?'':' folded'}"><div class="unit-h">${foldBtn('space:'+n,open,`the ${lbl(n)} space`,`<span class="fname">${esc(lbl(n))}</span> <span class="cnt">${count}</span>${open?'':foldInfo(leadName(n),busy)}`)}${spaceActs(n)}</div>${!open?'':top.length?`<div class="orow stack">${top.map(node).join('')}</div>${cols.length?`<div class="under">${row}</div>`:''}`:row}</div>`};
  // Who leads a space, for its folded header: a live lead, else the one on record (offline).
  const leadName=n=>[...(groups[n]||[]),...ghosts].find(x=>x.space===n&&x.leads)?.name||(local?leadOf[n]?.name:'')||'';
  // Spaces caught in a parent loop have no root; they are shown at the top level after the rest.
  const all=(fn)=>{const seen=new Set();let out=roots.map(n=>fn(n,seen)).join('');for(const n of Object.keys(groups).sort())if(!seen.has(n))out+=fn(n,seen);return out};
  // A space the settings name but no agent runs in (a lead record, a folder, a parent you set, one you just added)
  // gets a header row too, under the space it sits inside when that one is shown, so it can be changed or deleted here.
  const known=[...Object.keys(leadOf),...Object.values(cfg.folder_spaces||{}),...Object.keys(cfg.space_parents||{}),
    ...Object.values(cfg.space_parents||{}),...Object.values(cfg.agent_spaces||{}),...Object.keys(cfg.space_refs||{})];
  // A space whose herdr space closed is archived: kept, not listed until an agent is in it again.
  const empties=!local?[]:[...new Set(known)].filter(n=>n&&n!=='default'&&!groups[n]&&!(cfg.archived_spaces||{})[n]).sort();
  const upOf=n=>inside[n]?.parent??cfg.space_parents?.[n]??leadOf[n]?.parent??'';
  const emptyKids={},placed=new Set();for(const n of empties){const u=upOf(n);if(u&&u!==n&&(groups[u]||empties.includes(u))){(emptyKids[u]??=[]).push(n);placed.add(n)}}
  if(globals){allSpaces=[...new Set([...names,...empties])].filter(n=>n&&n!=='default').sort();spaceGroups=groups;spaceUp=upOf}
  // A space's header acts on the space: its lead, a new space inside it, where it sits, deleting it. Spaces have no rename.
  const spaceActs=n=>{if(n==='default')return '';const l=leadOf[n],live=(groups[n]||[]).some(x=>!x.remote&&!x.offline);
    return acts('sacts','s:'+n,`Actions for the ${n} space`,[live&&['pick',l?`Change the lead of ${n}`:`Pick the agent that leads ${n}`,`data-sact="lead" data-space="${esc(n)}"`,l?'Change lead…':'Pick lead…'],
      l&&['unlead',`Remove ${l.name} as lead of ${n}`,`data-clearlead="${esc(n)}"`,'Remove lead'],['sub',`Add a space inside ${n}`,`data-sact="sub" data-space="${esc(n)}"`,'Add space inside…'],
      ['parent',`Move ${n} inside another space`,`data-sact="parent" data-space="${esc(n)}"`,'Move to space…'],['del',`Delete the ${n} space`,`data-delspace="${esc(n)}"`,'Delete space',1]].filter(a=>a!==false&&a!==undefined&&a!==null),`${lbl(n)} space`)};
  // An agent's row acts on the agent with one click: message, move, rename, terminate (the star makes it lead). A slot an agent
  // can't use stays empty, so the buttons line up down the table.
  const I=d=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;
  const KEBAB='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="5" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="12" cy="19" r="1.6"/></svg>';
  const ICON={msg:I('M4 5h16v11H9l-5 4z'),move:I('M4 12h13M13 7l5 5-5 5M20 4v16'),name:I('M4 20h4L19 9l-4-4L4 16zM13 7l4 4'),end:I('M12 3v8M6.3 7a8 8 0 1 0 11.4 0'),
    pick:I('M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4 6.7 19.4l1.2-6L3.4 9.3l6-.7z'),unlead:I('M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4 6.7 19.4l1.2-6L3.4 9.3l6-.7zM4 4l16 16'),
    sub:I('M3 7l9-4 9 4-9 4zM3 12l5 2.2M3 17l9 4 3-1.3M18 13v8M14 17h8'),parent:I('M4 6h6l2 2h8v11H4zM10 14h7M14 11l3 3-3 3'),
    del:I('M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3')};
  // Each action is [icon, tooltip, data attributes, menu label, danger]. They live in one vertical-dots menu, each with
  // its label; right-clicking the row or the space's header opens the same menu where you clicked.
  const acts=(cls,key,menu,items,title)=>{const live=items.filter(Boolean);
    const btn=a=>`<button type="button" role="menuitem" class="ghost kitem${a[4]?' danger':''}" ${a[2]} title="${esc(a[1])}">${ICON[a[0]]}<span>${esc(a[3])}</span></button>`;
    return `<span class="${cls}">${live.length?`<details class="kebab" data-k="${esc(key)}"${openKebab===key?' open':''}><summary title="${esc(menu)}" aria-label="${esc(menu)}" aria-haspopup="menu">${KEBAB}</summary><div class="kmenu" role="menu" aria-label="${esc(menu)}"><div class="khead" aria-hidden="true">${esc(title)}</div>${live.map(btn).join('')}</div></details>`:''}</span>`};
  const rowActs=x=>x.offline||x.remote?'<span class="lacts"></span>':acts('lacts','a:'+x.id,`Actions for ${x.name}`,[['msg',`Message ${x.name}`,`data-ract="msg" data-id="${esc(x.id)}"`,'Message…'],
    x.leads||!x.space||x.space==='default'?null:['pick',`Make ${x.name} lead of ${x.space}`,`data-makelead="${esc(x.space)}" data-cwd="${esc(x.cwd)}" data-id="${esc(x.id)}"`,`Make lead of ${x.space}`],
    ['move',`Move ${x.name} to another space`,`data-ract="move" data-id="${esc(x.id)}"`,'Move to space…'],x.declared?null:['name',`Rename ${x.name}`,`data-ract="rename" data-id="${esc(x.id)}"`,'Rename…'],
    ['end',x.terminating?`${x.name} is ending`:`Terminate ${x.name}`,`data-terminate="${esc(x.id)}"${x.terminating?' disabled':''}`,x.terminating?'Ending':'Terminate',1]],x.name);
  // The list view: the same tree as the chart, one row per agent, each space indented under the lead that speaks for it.
  // The list view: one table. Each space is a header row; its lead and members are rows under it, with no indent: a
  // space inside another says so in its header, and the lead has the filled star. Columns: agent, status, what it's doing, context, open tasks, folder.
  const lrow=(x,d=0)=>{const where=[short(x.cwd),x.branch?'⎇ '+x.branch:''].filter(Boolean).map(esc).join(' ');
    const st=x.offline?'<span class="mut">offline</span>':x.stuck?`<span class="lbusy" style="color:var(--warn)" title="Claude Code refuses to start its turns: type a prompt in its terminal">${state(x)}</span>`:x.busy?`<span class="lbusy">${state(x)}</span>`:`<span class="lidle">${state(x)}</span>`;
    return `<div class="lrow${x.leads?' is-lead':''}${x.offline?' off':''}${x.id&&x.id===sel?' sel':''}"${x.offline?'':` data-sel="${esc(x.id)}" role="button" tabindex="0" aria-label="${esc(x.name)}, show details"`} style="--d:${d}">
      <span class="lid">${star(x,true)}<span class="ln" title="${esc(x.name)}">${esc(x.name)}</span><span class="lbadges">${badge(x)}</span></span>
      <span class="lalso">${alsoBadges(x)}</span>
      <span class="lst">${x.offline?'':`<span class="dot ${x.busy?'busy':''}"></span>`}${st}${x.sent_hour>=20?' '+rate(x):''}</span>
      <span class="lw${oldSummary(x)?' old':''}" title="${esc((x.summary||x.role||'')+(oldSummary(x)?` (set ${ago(x.summary_ts)} ago)`:''))}">${esc(headline(x)||x.role||(x.offline?'offline':''))}</span>
      <span class="lctx">${x.context==null?'':`${ctx(x)}<span>${x.context}%</span>`}</span>
      <span class="ltasks">${x.open_tasks?`<span class="pill acc" title="${x.open_tasks} open task${x.open_tasks>1?'s':''}">${x.open_tasks}</span>`:''}</span>
      <span class="lwhere mono" title="${esc(tilde(x.cwd))}">${where}${repinBtn(x)}${offBtn(x)}</span>${rowActs(x)}</div>`};
  const lhead='<div class="lhead" aria-hidden="true"><span>Agent</span><span>Status</span><span>Other spaces</span><span>Doing now</span><span>Context</span><span>Tasks</span><span></span></div>';
  const lspace=(n,seen,d=0)=>{if(seen.has(n))return '';seen.add(n);
    const nested=inside[n]&&inside[n].parent!==n;
    const head=nested?(leads[n]||[]):tops(n);
    const own=[...(groups[n]||[]).filter(x=>!isLead(x,n)&&!(x.leads&&!x.parent)).sort(rank).sort((a,b)=>a.name.localeCompare(b.name))];
    const ch=[...(kids[n]||[]),...(emptyKids[n]||[])].filter(c=>c!==n&&!seen.has(c)).sort();
    const body=own.map(x=>lrow(x,d)).join('')+ch.map(c=>lspace(c,seen,d+1)).join('');
    // Counted as the chart counts: a top-level lead and the leads of teams inside sit with this space; a team's own lead sits with its parent.
    const count=head.filter(x=>!x.offline).length+own.filter(x=>!x.offline).length;
    const up=nested?inside[n].parent:groups[n]?'':upOf(n);
    const busy=head.filter(x=>x.busy&&!x.offline).length+own.filter(x=>x.busy&&!x.offline).length;
    // Folded, only the header row stays; the spaces inside it were walked above all the same, so none shows twice.
    const open=!F['space:'+n];foldKeys.add('space:'+n);
    return `<div class="lspace${open?'':' folded'}" style="--d:${d}"><div class="lspace-h" style="--d:${d}">${foldBtn('space:'+n,open,`the ${lbl(n)} space`,`<svg class="sic" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7l9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4"/></svg><span class="kind">space</span> <span class="fname">${esc(lbl(n))}</span> <span class="cnt" title="Live agents listed under this space">${count} agent${count===1?'':'s'}</span>${open?'':foldInfo(leadName(n),busy)}${up?` <span class="small">inside ${esc(up)}</span>`:''}${groups[n]||head.length?'':' <span class="small">no agents running</span>'}`)}${spaceActs(n)}</div>
      ${!open?'':head.slice().sort(rank).map(x=>lrow(x,d)).join('')+(!body?'':head.length?`<div class="lsub led">${body}</div>`:`<div class="lflat">${body}</div>`)}</div>`};
  const emptyTail=seen=>{if(!withEmpties)return '';const tops=empties.filter(n=>!seen.has(n)&&!placed.has(n)),rest=()=>empties.filter(n=>!seen.has(n));
    const out=tops.map(n=>lspace(n,seen)).join('')+rest().map(n=>lspace(n,seen)).join('');
    return out?`<div class="lgroup-h">Spaces with no agent running</div>${out}`:''};
  // The list's rows (spaces with no agent running last) and the chart's boxes, each made only when asked for.
  const list=()=>{const seen=new Set();let out=roots.map(n=>lspace(n,seen)).join('');for(const n of Object.keys(groups).sort())if(!seen.has(n))out+=lspace(n,seen);return out+emptyTail(seen)};
  const chart=()=>all((n,seen)=>{const u=unit(n,seen);return u?`<div class="chart">${u}</div>`:''})+(withEmpties&&empties.length?`<div class="ltree">${emptyTail(new Set())}</div>`:'');
  return {list,chart,lrow,lhead}};
  $('#n-agents').textContent=p.peers.length||'';$('#n-msgs').textContent=m.messages.length||'';
  const g=build(p.peers,{globals:true});
  document.querySelectorAll('[data-alayout]').forEach(b=>{b.classList.toggle('on',b.dataset.alayout===aLayout);b.setAttribute('aria-pressed',b.dataset.alayout===aLayout)});
  // The machine filter shows only with agents on another machine; each machine by name once there are two others.
  const others=machines.filter(x=>!x.local),mseg=$('#amachine');mseg.hidden=!multi;
  mseg.innerHTML=!multi?'':[['all','All'],['here','This machine'],['others','Other machines'],...(others.length>1?others.map(x=>['host:'+x.host,x.host]):[])]
    .map(([v,t])=>`<button type="button" class="ghost small${mf===v?' on':''}" data-amachine="${esc(v)}" aria-pressed="${mf===v}"${v.startsWith('host:')?` title="Only the agents on ${esc(v.slice(5))}"`:''}>${esc(t)}</button>`).join('');
  // A search shows the matching agents as a flat list, whichever view is on, from the machines the filter shows.
  const aq=($('#asearch').value||'').trim().toLowerCase();
  $('#peers').classList.toggle('charts',aLayout==='chart'&&!aq&&!multi);
  const inView=multi?machines.filter(x=>machineShows(x,mf)).flatMap(x=>x.peers):p.peers;
  const hits=aq?inView.filter(x=>[x.name,x.cwd,x.branch,x.summary,x.space].join(' ').toLowerCase().includes(aq)):null;
  // One machine's group: its header (name, this machine, live and busy agents) above its spaces, folded like a space.
  const machine=x=>{const key='machine:'+(x.local?'':'@')+x.host,open=!F[key],n=x.peers.length,busy=x.peers.filter(y=>y.busy).length;foldKeys.add(key);
    const head=`<div class="mach-h">${foldBtn(key,open,x.host,`<svg class="sic" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h18v11H3zM8 20h8M12 16v4"/></svg><span class="kind">machine</span> <span class="fname">${esc(x.host)}</span>${x.local?' <span class="badge here">this machine</span>':''} <span class="cnt">${n} agent${n===1?'':'s'}${busy?`, ${busy} busy`:''}</span>`)}</div>`;
    if(!open)return {head,list:'',chart:''};
    const t=build(x.peers,{local:x.local,empties:x.local&&mf==='all'}),none=`<div class="empty">No live agents on ${x.local?'this machine':esc(x.host)}.</div>`;
    return {head,list:t.list()||none,chart:t.chart()||none}};
  const groupsHtml=()=>{const shown=machines.filter(x=>machineShows(x,mf)).map(machine);
    return aLayout==='list'?`<div class="ltree">${g.lhead}${shown.map(x=>`<div class="mgroup">${x.head}${x.list}</div>`).join('')}</div>`
      :shown.map(x=>`<div class="mgroup">${x.head}${x.chart?`<div class="mbody charts">${x.chart}</div>`:''}</div>`).join('')};
  const hadFocus=document.activeElement?.closest?.('#peers [data-fold]')?.dataset.fold;
  $('#peers').innerHTML=!p.peers.length?'<div class="empty">No live agents. Start Claude Code with the peerlink plugin.</div>'
    :hits?`<div class="ltree">${hits.length?g.lhead:''}<div class="lspace"><div class="lspace-h">${hits.length} match${hits.length===1?'':'es'}</div><div class="lflat">${hits.map(x=>g.lrow(x)).join('')||'<div class="empty">No agent matches.</div>'}</div></div></div>`
    :multi?groupsHtml()
    :aLayout==='list'?`<div class="ltree">${g.lhead}${g.list()}</div>`:g.chart();
  // A live refresh redraws the list: a header that had the keyboard keeps it.
  if(hadFocus)[...document.querySelectorAll('#peers [data-fold]')].find(b=>b.dataset.fold===hadFocus)?.focus();
  // Agents not running now: kept 60 days, unless you delete them here. A running one can't be: it registers again.
  const off=offList=p.offline||[],offOpen=$('#offagents details')?.open;
  $('#offagents').innerHTML=off.length?`<details class="how"${offOpen?' open':''}><summary>Offline agents (${off.length})</summary><div class="mlist">${off.map(a=>`<div class="mrow"><span><b>${esc(a.name)}</b> <span class="mut small">${esc(tilde(a.cwd))}, last seen ${a.seen?ago(a.seen)+' ago':'never'}</span></span> <button class="ghost small" data-delagent="${esc(a.id)}" data-name="${esc(a.name)}">Delete</button></div>`).join('')}</div></details>`:'';
  // Agents still on older plugin code: they keep working, but get fixes only after /reload-plugins. The daemon runs
  // the newest peerlink installed, so the fix is a reload, not an update. Each reloads itself when next idle; one
  // whose queued reload hasn't run in 5 minutes is stuck (a dialog open in its terminal, or no turn ever ending).
  const behind=p.peers.filter(x=>x.stale&&!x.remote);
  const stuck=behind.filter(x=>!x.reload_queued||Date.now()/1000-x.reload_queued>300);
  // One line, the names behind a click. Dismissed, it stays away until the set of agents on an old plugin changes.
  const staleKey=stuck.map(x=>x.name).sort().join(','),bar=$('#stalebar');let gone='';try{gone=localStorage.getItem('pl.stale.dismissed')||''}catch(e){}
  bar.style.display=stuck.length&&gone!==staleKey?'flex':'none';bar.dataset.key=staleKey;
  if(stuck.length&&bar.dataset.shown!==staleKey){bar.dataset.shown=staleKey;
    bar.innerHTML=`<details><summary><b>${stuck.length} agent${stuck.length>1?'s':''} need${stuck.length>1?'':'s'} <span class="mono">/reload-plugins</span></b> <span class="mut">for the newer peerlink plugin, show which</span></summary>
      <div class="small">${stuck.map(x=>esc(x.name)+(x.reload_queued?` <span class="mut">(reload waiting ${ago(x.reload_queued)})</span>`:'')).join(', ')}. Run <span class="mono">/reload-plugins</span> in ${stuck.length>1?'each':'it'}, or terminate it.</div></details>
      <button class="ghost small" data-stalehide title="Hide until another agent needs it">Dismiss</button>`}
  const picked=p.peers.find(x=>x.id===sel);
  const panel=picked?agentPanel(picked,p.peers.filter(y=>y.id!==picked.id&&y.cwd===picked.cwd&&y.space===picked.space)):'';
  // Never redraw the panel under someone editing it.
  if(panel!==lastPanel&&!(editing&&picked&&$('#agentform')?.dataset.id===picked.id)){
    // A section you opened stays open when the panel is drawn again (a busy agent's record changes every few seconds).
    const opened=[...document.querySelectorAll('#detail details[open] > summary')].map(s=>s.textContent);
    $('#detail').innerHTML=panel;lastPanel=panel;
    for(const d of document.querySelectorAll('#detail details'))if(opened.includes(d.querySelector(':scope > summary')?.textContent))d.open=true}
  // The open panel takes room beside the chart rather than covering part of it.
  document.body.classList.toggle('drawer',!!picked);
  livePeers=p.peers;lastMsgs=m.messages;renderMessages(lastMsgs);renderTasks();renderFeedback();renderInbox();renderSchedules();
}
// Schedules: what's active or waiting first; the ones that ended fold away. Each says who'd get it now.
let allSched=[],schedEdit='';
const openSched=new Set(),SCHED_ICON='<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2"/></svg>';
document.addEventListener('toggle',e=>{const d=e.target;if(!d.matches?.('details.sched'))return;d.open?openSched.add(d.dataset.sched):openSched.delete(d.dataset.sched)},true);
function renderSchedules(force){
  const live=c=>c.status==='active'||c.status==='pending';
  $('#n-sched').textContent=allSched.filter(live).length||'';
  // Pick an agent, by name: several can share a folder.
  const agents=livePeers.filter(x=>!x.remote).sort((a,b)=>a.name.localeCompare(b.name));
  const opts=(cur,extra='')=>extra+agents.map(x=>`<option value="${esc(x.name)}" ${x.name===cur?'selected':''}>${esc(x.name)}, ${esc(tilde(x.cwd))}</option>`).join('');
  const pick=$('#schedagents');if(document.activeElement!==pick){const was=pick.value;pick.innerHTML=opts(was,'<option value="">Pick an agent</option>')}
  // Never redraw a schedule under someone editing it.
  if(schedEdit&&!force)return;
  const when=t=>t?new Date(t*1000).toLocaleString([], {weekday:'short',month:'short',day:'numeric',hour:'numeric',minute:'2-digit'}):'';
  const local=t=>{const d=new Date(t*1000),z=n=>String(n).padStart(2,'0');return `${d.getFullYear()}-${z(d.getMonth()+1)}-${z(d.getDate())} ${z(d.getHours())}:${z(d.getMinutes())}`};
  const btn=(attr,id,label,cls='')=>`<button class="ghost small ${cls}" ${attr}="${esc(id)}">${label}</button>`;
  const actions=c=>btn('data-schededit',c.id,'Edit')+(c.status==='pending'?`<button class="ghost small" data-schedok="${esc(c.id)}" data-act="approve">Approve</button><button class="ghost small" data-schedok="${esc(c.id)}" data-act="deny">Deny</button>`
    :c.status==='active'?btn('data-schedcancel',c.id,'Cancel','danger'):['cancelled','denied','expired'].includes(c.status)?btn('data-schedon',c.id,'Enable again'):'');
  // Who gets it: the agent named while it runs in the folder, else the folder's agent, else a new one or none.
  const route=c=>c.goes_to?`goes to <b>${esc(c.goes_to)}</b>`
    :c.agent?`<span style="color:var(--warn)">${esc(c.agent)} isn't running</span>: ${c.start?`starts it again in ${esc(tilde(c.folder))}`:'the run waits an hour for it'}`
    :c.start?`no agent running there: starts one`:`no agent running there: waits for one`;
  const card=c=>schedEdit===c.id?`<form class="card" data-schedform="${esc(c.id)}"><div class="addline"><b>${esc(c.id)}</b><span class="chip">${esc(c.status)}</span>
      <select name="target" class="grow">${opts(c.agent,c.agent&&!agents.some(x=>x.name===c.agent)?`<option value="${esc(c.agent)}" selected>${esc(c.agent)} (not running)</option>`:!c.agent?`<option value="" selected>Any agent in ${esc(tilde(c.folder))}</option>`:'')}</select>
      <input name="when" type="text" value="${esc(c.cron||local(c.at))}" placeholder="0 9 * * 1-5, or in 2h" style="width:190px"></div>
    <textarea name="prompt" rows="4" style="margin-top:8px;width:100%">${esc(c.prompt)}</textarea>
    <input name="prompt_file" type="text" value="${esc(c.prompt_file?tilde(c.prompt_file):'')}" placeholder="Playbook file, read fresh at each run (optional)" style="margin-top:8px">
    <div class="addline" style="margin-top:8px"><label class="check small"><input type="checkbox" name="start" ${c.start?'checked':''}> Start it when it isn&#39;t running</label>
      <button type="submit">Save</button><button type="button" class="ghost" data-schededit="">Cancel</button><span class="small err" data-schedmsg></span></div></form>`
    :`<details class="plat sched" data-sched="${esc(c.id)}" ${openSched.has(c.id)||c.status==='pending'?'open':''}><summary>
      <span class="plogo" style="background:${c.status==='active'?'var(--acc)':c.status==='pending'?'var(--warn)':'var(--mut)'}">${SCHED_ICON}</span>
      <span class="ptitle"><b>${esc(c.agent||tilde(c.folder))} <span class="mut" style="font-weight:400">${esc(c.when_text)}</span></b><span class="psub">${esc(c.prompt.replace(/\s+/g,' ').slice(0,160))}</span></span>
      <span class="pstate">${c.status==='active'?'':`<span class="pill${c.status==='pending'?' warn':''}">${esc(c.status==='pending'?'needs approval':c.status)}</span>`}<span class="small mut">${c.next_run&&live(c)?'next '+when(c.next_run):c.runs?'last '+when(c.last_run):''}</span></span><span class="chev" aria-hidden="true"></span></summary>
    <div class="pbody" style="padding-top:12px"><div class="md">${md(c.prompt)}</div>${c.prompt_file?`<div class="small" style="margin-top:6px">Playbook <span class="mono">${esc(tilde(c.prompt_file))}</span>, read fresh at each run${c.book_err?`, <span style="color:var(--warn)">couldn't be read last run</span>`:''}</div>`:''}
    <div class="small mut" style="margin-top:8px">${esc(c.id)}, ${live(c)?route(c)+', ':''}by ${esc(c.requester?.name||'you')}${c.agent?`, in <span class="mono">${esc(tilde(c.folder))}</span>`:''}${c.runs?`, ran ${c.runs}×, last ${when(c.last_run)}${c.note?': '+esc(c.note):''}`:''}${c.status==='pending'?', waiting for your approval':''}</div>
    <div class="addline" style="margin-top:10px">${actions(c)}</div></div></details>`;
  const on=allSched.filter(live),ended=allSched.filter(c=>!live(c));
  $('#schedlist').innerHTML=(on.map(card).join('')||'<div class="empty">No schedules running.</div>')
    +(ended.length?`<details ${ended.some(c=>c.id===schedEdit)?'open':''}><summary class="small mut" style="cursor:pointer;margin-top:4px">Ended (${ended.length})</summary><div style="display:flex;flex-direction:column;gap:8px;margin-top:8px">${ended.map(card).join('')}</div></details>`:'')}
document.addEventListener('click',e=>{const b=e.target.closest('[data-schededit]');if(!b)return;schedEdit=b.dataset.schededit;renderSchedules(true)});
document.addEventListener('submit',async e=>{const f=e.target.closest('[data-schedform]');if(!f)return;e.preventDefault();const v=n=>f.elements[n].value.trim();
  const w=v('when'),cron=/^\S+\s+\S+\s+\S+\s+\S+\s+\S+$/.test(w)&&!/^in\s/i.test(w)&&!/^\d{4}-/.test(w);
  const r=await post(`/api/schedules/${encodeURIComponent(f.dataset.schedform)}`,{...(v('target')?{agent:v('target')}:{}),prompt:v('prompt'),prompt_file:v('prompt_file'),...(cron?{cron:w}:{at:w}),start:f.elements.start.checked});
  if(r.error){f.querySelector('[data-schedmsg]').textContent=r.error;return}
  schedEdit='';refresh(true)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-schedok]');if(!b)return;
  const r=await post('/api/inbox',{kind:'approval',id:b.dataset.schedok,action:b.dataset.act});if(r.error)tell(r.error);refresh(true)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-schedon]');if(!b)return;
  const r=await post(`/api/schedules/${encodeURIComponent(b.dataset.schedon)}/enable`);if(r.error)tell(r.error);refresh(true)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-schedcancel]');if(!b)return;
  if(!await ask(`Cancel ${b.dataset.schedcancel}?`))return;const r=await post(`/api/schedules/${encodeURIComponent(b.dataset.schedcancel)}/cancel`);if(r.error)tell(r.error);refresh(true)});
document.addEventListener('submit',async e=>{if(e.target.id!=='schedform')return;e.preventDefault();const f=e.target,v=n=>f.elements[n].value.trim();
  const w=v('when'),cron=/^\S+\s+\S+\s+\S+\s+\S+\s+\S+$/.test(w)&&!/^in\s/i.test(w)&&!/^\d{4}-/.test(w);
  const r=await post('/api/schedules',{agent:v('target'),prompt:v('prompt'),prompt_file:v('prompt_file'),...(cron?{cron:w}:{at:w}),start:f.elements.start.checked});
  const out=$('#schedmsg');out.className='small '+(r.error?'err':'ok');out.textContent=r.error||`Added ${r.schedule.id}`;
  if(!r.error){f.elements.prompt.value='';f.elements.prompt_file.value='';f.elements.when.value=''}refresh(true)});
// Approvals: one row per request waiting on your yes or no.
let inbox=[];
// A list split into panels (Approvals by agent, Feedback by status); one you open or close stays that way across redraws.
const grpState={};
document.addEventListener('toggle',e=>{const d=e.target;if(d.matches?.('details.grp'))grpState[d.dataset.grp]=d.open},true);
const initial=n=>esc(String(n||'?').replace(/^[^a-z0-9]+/i,'').slice(0,1).toUpperCase()||'?');
const grp=(key,{title,sub='',state='',bg='var(--mut)',icon,open=true},body)=>`<details class="plat grp" data-grp="${esc(key)}" ${(grpState[key]??open)?'open':''}><summary>
  <span class="plogo" style="background:${bg}">${icon||`<b style="color:var(--on-acc)">${initial(title)}</b>`}</span><span class="ptitle"><b>${esc(title)}</b><span class="psub">${sub}</span></span>
  <span class="pstate">${state}</span><span class="chev" aria-hidden="true"></span></summary><div class="pbody grpbody">${body}</div></details>`;
function renderInbox(){
  $('#n-inbox').textContent=inbox.length||'';
  $('#nav-inbox').style.display=inbox.length?'':'none';
  if(document.activeElement?.closest?.('#inboxlist'))return;
  const sched=i=>i.kind==='approval'&&/^c\d+$/.test(i.id),boot=i=>i.kind==='approval'&&/^b\d+$/.test(i.id),rule=i=>i.kind==='approval'&&/^r\d+$/.test(i.id);
  const btn=(a,t)=>`<button class="ghost small" data-iact="${a}">${t}</button>`;
  const item=i=>`<div class="task" data-ikind="${esc(i.kind)}" data-iid="${esc(i.id)}"><div class="mh"><span class="tchip open">${sched(i)?'wants a schedule':boot(i)?'after a restart':rule(i)?'wants a rule':'wants a new agent'}</span><b class="ititle">${esc(plain(i.title))}</b><span class="when">${esc(i.id)}, waiting ${ago(i.since)}</span></div>
    <div class="small mut">from <b>${esc(i.who)}</b></div>
    ${(()=>{// The title is the first line, cut: when it was cut, the body keeps the whole text so nothing is lost mid-word.
      const t=i.text.trim(),[first,...rest]=t.split('\n'),more=first.trim()===i.title.trim()?rest.join('\n').trim():t;return more?`<div class="ftext md">${md(more)}</div>`:''})()}
    <div class="tact">${btn('approve',sched(i)||rule(i)?'Approve':boot(i)?'Resume them':'Approve and start it')}${btn('deny','Deny')}</div></div>`;
  // By who's asking, the longest waiting first; a lone item still sits in its agent's panel.
  const byWho=new Map();for(const i of inbox){const k=i.who||'an agent';if(!byWho.has(k))byWho.set(k,[]);byWho.get(k).push(i)}
  const kinds=l=>[...new Set(l.map(i=>sched(i)?'schedule':boot(i)?'resume':rule(i)?'rule':'new agent'))].join(', ');
  $('#inboxlist').innerHTML=[...byWho].sort((a,b)=>Math.min(...a[1].map(i=>i.since))-Math.min(...b[1].map(i=>i.since))).map(([who,l])=>grp('inbox:'+who,{title:who,sub:esc(kinds(l)),
      state:`<span class="pill warn">${l.length}</span><span class="small mut">waiting ${ago(Math.min(...l.map(i=>i.since)))}</span>`,bg:'var(--acc)'},l.map(item).join(''))).join('')
    ||`<div class="empty">Nothing waits for your approval.</div>`}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-iact]');if(!b)return;const row=b.closest('[data-iid]');
  if(b.dataset.iact==='approve'&&!/^[cr]\d+$/.test(row.dataset.iid)&&!await ask(/^b\d+$/.test(row.dataset.iid)?'Resume these agents? Each starts again in its folder with claude --resume.':'Start a new Claude Code session in that folder?'))return;
  const r=await post('/api/inbox',{kind:row.dataset.ikind,id:row.dataset.iid,action:b.dataset.iact});
  if(r.error)tell(r.error);document.activeElement?.blur();refresh(true)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-makelead],[data-clearlead]');if(!b)return;e.stopPropagation();
  const space=b.dataset.makelead||b.dataset.clearlead;
  // An offline lead: delete its agent, which takes the lead with it; one with no record left just stops leading.
  const gone=b.dataset.off&&(offList.find(a=>a.cwd===b.dataset.offcwd&&a.name===b.dataset.off)||offList.find(a=>a.cwd===b.dataset.offcwd));
  if(gone){if(!await ask(`Delete ${gone.name}? It's offline: it stops leading ${space}, and its settings and the spaces you set for it go.`))return;
    const r=await post(`/api/agents/${encodeURIComponent(gone.id)}/delete`);if(r.error)tell(r.error);refresh(true);return}
  if(b.dataset.clearlead&&!await ask(b.dataset.off?`Remove ${b.dataset.off}, offline, as the lead of ${space}? The space has no lead until you pick one.`:`Clear the lead of ${space}? Work sent to the space won't reach anyone until you pick a new lead.`,{ok:b.dataset.off?'Remove':'Clear'}))return;
  const r=await post(`/api/spaces/${encodeURIComponent(space)}/lead`,{cwd:b.dataset.cwd||'',id:b.dataset.makelead?b.dataset.id||'':''});if(r.error)tell(r.error);refresh(true)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-repin]');if(!b)return;e.stopPropagation();
  if(!await ask(`Make ${b.dataset.who} the lead of ${b.dataset.repin} again? Its last lead is gone, and ${b.dataset.who} runs in its folder under its name.`,{ok:'Re-pin'}))return;
  const r=await post(`/api/spaces/${encodeURIComponent(b.dataset.repin)}/repin`,{id:b.dataset.id});if(r.error)tell(r.error);else toast(`${r.lead} leads ${r.space} again.`);refresh(true)});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-clearctx]');if(!b)return;
  const x=livePeers.find(p=>p.id===b.dataset.clearctx);if(!await ask(`Clear ${x?x.name:'this agent'}'s context? It starts a fresh conversation after the turn it's in.`))return;
  const r=await post(`/api/sessions/${encodeURIComponent(b.dataset.clearctx)}/clear`);if(r.error)tell(r.error);else{const m=$('#clearmsg');if(m)m.textContent='Asked: it clears after its current turn.'}});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-terminate]');if(!b)return;
  const x=livePeers.find(p=>p.id===b.dataset.terminate);if(!await ask(`End ${x?x.name:'this agent'}? Its session closes after the turn it's in.`))return;
  const r=await post(`/api/sessions/${encodeURIComponent(b.dataset.terminate)}/terminate`);if(r.error)tell(r.error);refresh(true)});
// A roster row opens its agent; a button in the row does its own thing instead.
// The open vertical-dots menu survives a refresh; a click anywhere else, or on one of its actions, closes it.
var openKebab='';
document.addEventListener('click',e=>{const t=e.target.closest('#navtoggle'),n=document.querySelector('nav');if(!n)return;
  const open=t?!n.classList.contains('open'):false;if(!t&&!(n.classList.contains('open')&&(e.target.closest('#navlinks a')||!e.target.closest('nav'))))return;
  n.classList.toggle('open',open);document.getElementById('navtoggle').setAttribute('aria-expanded',String(open))});
// A right-click opens the menu where you clicked (kebabAt), kept there across a refresh; the ⋮ button opens it below itself.
var kebabAt=null;
const placeKebab=k=>{const m=k.querySelector('.kmenu');if(!m)return;m.classList.toggle('at',!!kebabAt);m.style.left=m.style.top='';
  if(kebabAt){const w=m.offsetWidth,h=m.offsetHeight,x=Math.max(4,Math.min(kebabAt.x,innerWidth-w-4)),y=Math.max(4,Math.min(kebabAt.y,innerHeight-h-4));m.style.left=x+'px';m.style.top=y+'px';
    // The table's container query makes it the box a fixed menu is placed in: shift by where the menu actually landed.
    const r=m.getBoundingClientRect();if(Math.abs(r.left-x)>1||Math.abs(r.top-y)>1){m.style.left=(2*x-r.left)+'px';m.style.top=(2*y-r.top)+'px'}}};
document.addEventListener('toggle',e=>{const k=e.target.closest?.('details.kebab');if(!k)return;if(k.open){openKebab=k.dataset.k;document.querySelectorAll('details.kebab[open]').forEach(o=>{if(o!==k)o.open=false});placeKebab(k)}else if(openKebab===k.dataset.k){openKebab='';kebabAt=null}},true);
const kebabOf=t=>t.closest?.('.lrow[data-sel],.lspace-h,.unit-h')?.querySelector('details.kebab');
const openMenu=(k,at,focus)=>{kebabAt=at;k.open=true;placeKebab(k);if(focus)k.querySelector('.kmenu button:not(:disabled)')?.focus()};
document.addEventListener('click',e=>{if(e.target.closest('details.kebab>summary'))kebabAt=null},true);
document.addEventListener('contextmenu',e=>{if(e.target.closest('input,textarea,a'))return;const k=kebabOf(e.target);if(!k)return;e.preventDefault();openMenu(k,{x:e.clientX,y:e.clientY},false)});
// Keyboard: Enter or Space on ⋮ opens the menu on its first action; the menu key or Shift+F10 on a row does too.
// Arrows, Home and End move through the actions; Escape or Tab closes it and Escape returns to the ⋮ button.
document.addEventListener('keydown',e=>{const s=e.target.closest?.('details.kebab>summary');
  if(s&&(e.key==='Enter'||e.key===' '||e.key==='ArrowDown')&&!s.parentElement.open){e.preventDefault();openMenu(s.parentElement,null,true);return}
  if((e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10'))&&!e.target.closest('.kmenu')){const k=kebabOf(e.target);if(k){e.preventDefault();const r=e.target.getBoundingClientRect();openMenu(k,{x:r.left+24,y:r.top+r.height/2},true)}return}
  const m=e.target.closest?.('.kmenu');if(!m)return;const items=[...m.querySelectorAll('button:not(:disabled)')],i=items.indexOf(e.target),k=m.closest('details.kebab');
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();items[(i+(e.key==='ArrowDown'?1:-1)+items.length)%items.length]?.focus()}
  else if(e.key==='Home'||e.key==='End'){e.preventDefault();items[e.key==='Home'?0:items.length-1]?.focus()}
  else if(e.key==='Escape'){e.preventDefault();k.open=false;k.querySelector('summary').focus()}
  else if(e.key==='Tab')k.open=false});
document.addEventListener('keydown',e=>{if(e.key!=='Escape')return;const k=document.querySelector('details.kebab[open]');if(k&&!e.target.closest?.('.kmenu')){k.open=false}});
document.addEventListener('click',e=>{const k=e.target.closest('details.kebab');document.querySelectorAll('details.kebab[open]').forEach(o=>{if(o!==k||e.target.closest('.kmenu button'))o.open=false})});
document.addEventListener('click',e=>{const r=e.target.closest('.lrow[data-sel]');if(!r||e.target.closest('button,a,input,select,details'))return;
  sel=sel===r.dataset.sel?'':r.dataset.sel;editing=false;refresh(true)});
document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches?.('.lrow[data-sel]')){e.preventDefault();e.target.click()}});
// An agent row's one-click actions. Make lead and Terminate use the buttons the agent's panel has (data-makelead, data-terminate).
document.addEventListener('click',async e=>{const b=e.target.closest('[data-ract]');if(!b)return;
  const x=livePeers.find(p=>p.id===b.dataset.id);if(!x)return;let r;
  if(b.dataset.ract==='msg'){
    const v=await askForm(`Message ${x.name}. It arrives as a message from you; its reply shows in Messages.`,
      `<label>Message<textarea name="text" rows="4" required></textarea></label><label class="check"><input type="checkbox" name="astask"> Send as a task</label>`,{ok:'Send'});
    if(!v||!v.text)return;r=await post('/api/web/send',{to:x.id,text:v.text,kind:v.astask?'task':'message'});
    if(!r.error)toast(`Sent to ${r.to}${r.task?` as task ${r.task}`:''}.`)}
  if(b.dataset.ract==='move'){const here=x.space&&x.space!=='default'?x.space:'';
    const v=await askForm(x.leads?`Move ${x.name} to another space? It leads ${x.space}: another agent will lead it instead, and ${x.name} loses its peers there.`
      :`Move ${x.name} to another space? Other agents in its folder (${tilde(x.cwd)}) stay where they are.`,
      `<label>Space<input name="space" type="text" list="movespaces" value="${esc(here)}" placeholder="unassigned" required><span class="hint">A name that's new makes a new space. Type unassigned to take it out of every space.</span></label>
       <datalist id="movespaces">${['unassigned',...allSpaces].filter(n=>n!==here).map(n=>`<option value="${esc(n)}">`).join('')}</datalist>`,{ok:'Move'});
    if(!v||!v.space||v.space===here)return;r=await post('/api/folders/space',{cwd:x.cwd,id:x.id,space:v.space});
    if(!r.error)toast(`${x.name} moved to ${v.space}.`)}
  if(b.dataset.ract==='rename'){const cur=cfg.sessions?.[x.id]?.nickname||'';
    const v=await askForm(`Rename ${x.name}. Other agents call it by this name; its folder keeps it. Leave it empty for its folder's name.`,
      `<label>Name<input name="nickname" type="text" value="${esc(cur)}" placeholder="${esc(x.name)}" maxlength="40"></label>`,{ok:'Rename'});
    if(!v||v.nickname===cur)return;r=await post(`/api/sessions/${encodeURIComponent(x.id)}/config`,{nickname:v.nickname});
    if(!r.error){cfg.sessions=r.sessions;toast(`Renamed to ${v.nickname||"its folder's name"}.`)}}
  if(r?.error)tell(r.error);lastPanel='';refresh(true)});
// A space header's actions: pick its lead, add a space inside it, choose where it sits. Remove lead and Delete use
// the shared data-clearlead and data-delspace buttons.
document.addEventListener('click',async e=>{const b=e.target.closest('[data-sact]');if(!b)return;const n=b.dataset.space;let r;
  if(b.dataset.sact==='lead'){const live=(spaceGroups[n]||[]).filter(x=>!x.remote&&!x.offline).sort((a,c)=>a.name.localeCompare(c.name)),cur=leadOf[n];
    const v=await askForm(`Who leads ${n}? Work sent to the space goes to its lead. The old lead and the new one are told.`,
      `<label>Lead<select name="id">${live.map(x=>`<option value="${esc(x.id)}"${x.leads?' selected':''}>${esc(x.name)}</option>`).join('')}</select></label>`,{ok:'Make lead'});
    const x=v&&live.find(y=>y.id===v.id);if(!x||x.leads&&cur?.how==='set')return;
    r=await post(`/api/spaces/${encodeURIComponent(n)}/lead`,{cwd:x.cwd,id:x.id});if(!r.error)toast(`${x.name} leads ${n}.`)}
  if(b.dataset.sact==='sub'){
    const v=await askForm(`Add a space inside ${n}. Its lead will speak for it in ${n}. Put agents in it with Move on their rows.`,
      `<label>Name<input name="name" type="text" required maxlength="40" placeholder="design" autocomplete="off"><span class="hint">Lowercase letters, digits, dots, dashes.</span></label>`,{ok:'Add subspace'});
    if(!v||!v.name)return;r=await post(`/api/spaces/${encodeURIComponent(v.name)}/parent`,{parent:n});
    if(!r.error){(cfg.space_parents??={})[r.space]=n;toast(`${r.space} is inside ${n}.`)}}
  if(b.dataset.sact==='parent'){const up=spaceUp(n);
    const v=await askForm(`Where does ${n} sit? Its lead then speaks for it in the space you pick.`,
      `<label>Inside<select name="parent"><option value="">top level</option>${allSpaces.filter(o=>o!==n).map(o=>`<option${o===up?' selected':''}>${esc(o)}</option>`).join('')}</select></label>`,{ok:'Move'});
    if(!v||v.parent===up)return;r=await post(`/api/spaces/${encodeURIComponent(n)}/parent`,{parent:v.parent});
    if(!r.error){(cfg.space_parents??={})[n]=v.parent;toast(v.parent?`${n} is inside ${v.parent}.`:`${n} is at the top level.`)}}
  if(r?.error)tell(r.error);lastView='';refresh(true)});
// Feedback: newest first; accepting one opens a task for peerlink's maintainer.
let allFeedback=[];
function renderFeedback(){
  $('#n-feedback').textContent=allFeedback.filter(f=>f.status==='new').length||'';
  if(document.activeElement?.closest?.('#fblist'))return;
  const st=$('#fstatus').value,ty=$('#ftype').value;
  const shown=allFeedback.filter(f=>(!st||f.status===st)&&(!ty||f.type===ty)).sort((a,b)=>b.ts-a.ts);
  const btn=(s,label)=>`<button class="ghost small" data-fact="${s}">${label}</button>`;
  const fbRow=f=>{const task=allTasks.find(t=>t.id===f.task);let [head,...rest]=f.text.split('\n');
    // A long first line is cut to a headline; the rest of it reads below.
    if(head.length>120){const cut=head.lastIndexOf(' ',120)>60?head.lastIndexOf(' ',120):120;rest=[head.slice(cut).trim(),...rest];head=head.slice(0,cut)+'…'}
    return `<div class="task" data-fb="${esc(f.id)}"><div class="mh"><span class="tchip ${esc(f.type)}">${esc(f.type)}</span><span class="tchip ${esc(f.status)}">${esc(f.status)}</span><b>${esc(head)}</b><span class="when">${esc(f.id)}, ${ago(f.ts)} ago</span></div>
      <div class="small mut">${esc(f.from_name||'an agent')}${f.space?', '+esc(f.space):''}, plugin ${esc(f.plugin||'?')}, daemon ${esc(f.daemon||'?')}${task?`, task ${esc(task.id)} ${esc(TSTATE[task.status]||task.status)} with <b>${esc(task.owner)}</b>`:''}</div>
      ${rest.join('\n').trim()?`<div class="ftext md">${md(rest.join('\n').trim())}</div>`:''}
      <div class="tact"><input class="small" data-fnote placeholder="Note (optional)" value="${esc(f.note||'')}">
      ${f.status==='new'?btn('accepted','Accept')+btn('dismissed','Dismiss'):f.status==='accepted'?btn('done','Mark done')+btn('dismissed','Dismiss'):btn('new','Back to new')}</div></div>`};
  // All statuses: a panel each, the ones that need you open. One status picked: just its list.
  const FB={new:['New','Not looked at yet','var(--acc)',true],accepted:['Accepted','Handed to the peerlink agent as a task','var(--warn)',true],done:['Done','Fixed or built','var(--ok)',false],dismissed:['Dismissed','Not acted on','var(--mut)',false]};
  $('#fblist').innerHTML=(st?shown.map(fbRow).join(''):Object.entries(FB).map(([k,[title,sub,bg,open]])=>{const l=shown.filter(f=>f.status===k);
      return l.length?grp('fb:'+k,{title,sub,bg,open,state:`<span class="pill">${l.length}</span>`},l.map(fbRow).join('')):''}).join(''))
    ||`<div class="empty">${allFeedback.length?'Nothing here.':'No feedback yet.'}</div>`}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-fact]');if(!b)return;const row=b.closest('[data-fb]');
  const r=await post('/api/issues/'+encodeURIComponent(row.dataset.fb),{status:b.dataset.fact,note:row.querySelector('[data-fnote]').value});
  if(r.error)tell(r.error);document.activeElement?.blur();refresh(true)});
document.addEventListener('change',async e=>{const t=e.target;
  if(t.id==='fstatus'||t.id==='ftype'){renderFeedback();return}
  if(t.dataset.fnote!==undefined){const r=await post('/api/issues/'+encodeURIComponent(t.closest('[data-fb]').dataset.fb),{note:t.value});if(r.error)tell(r.error);t.blur();refresh(true)}});
// Tasks: one row each, its subtasks under it. The Tasks page and an agent's Tasks tab share the row.
let allTasks=[],panelTab='about';
const TSTATE={open:'open',in_progress:'in progress',done:'done',failed:'failed',cancelled:'cancelled'};
const isLive=t=>t.status==='open'||t.status==='in_progress';
// A task's record: what its owner reported, what it's blocked on, notes from above and what you decided.
const TKIND={progress:'progress',blocked:'blocked',note:'note',decision:'decision',closed:'closed'};
const taskLog=t=>(t.blocked&&isLive(t)?`<div class="tblocked"><b>Blocked:</b> ${esc(t.blocked)}</div>`:'')
  +((t.log||[]).length?`<details class="tlog" data-tlog="${esc(t.id)}" ${openLogs.has(t.id)?'open':''}><summary>Record (${t.log.length})</summary>${t.log.slice().reverse().map(e=>`<div class="te ${esc(e.kind)}"><span class="k">${esc(TKIND[e.kind]||e.kind)}, ${esc(e.by)}, ${ago(e.ts)} ago</span><div class="md">${md(e.text)}</div></div>`).join('')}</details>`:'');
const openLogs=new Set();
document.addEventListener('toggle',e=>{const d=e.target;if(!d.dataset||!d.dataset.tlog)return;d.open?openLogs.add(d.dataset.tlog):openLogs.delete(d.dataset.tlog)},true);
// A summary unchanged for two hours may describe work that's long done: shown dimmed, with its age.
const oldSummary=x=>!!(x.summary&&x.summary_ts&&Date.now()/1000-x.summary_ts>7200);
const ago=ts=>{const d=Date.now()/1000-ts;return d<90?Math.round(d)+'s':d<5400?Math.round(d/60)+'m':d<129600?Math.round(d/3600)+'h':Math.round(d/86400)+'d'};
function taskRow(t,sub){const kids=allTasks.filter(x=>x.parent===t.id);
  return `<div class="task${sub?' sub':''}" data-task="${esc(t.id)}"><div class="mh"><span class="tchip ${esc(t.status)}">${TSTATE[t.status]||esc(t.status)}</span><b>${esc(t.title)}</b><span class="when">${esc(t.id)}, ${ago(t.created)} ago</span></div>
    <div class="small mut">${esc(t.requester?.name||'?')} → <b>${esc(t.owner)}</b>${t.space?', '+esc(t.space):''}${kids.length?`, ${kids.filter(k=>k.status==='done').length} of ${kids.length} subtasks done`:''}${!isLive(t)?', closed '+ago(t.updated)+' ago':''}</div>
    ${t.note?`<div class="note md">${md(t.note)}</div>`:''}${taskLog(t)}
    <div class="tact">${isLive(t)?'<button class="ghost small" data-tact="cancelled">Cancel</button>':'<button class="ghost small" data-tact="open">Reopen</button>'}${agentSelect('','data-treassign','Reassign to…')}</div></div>`}
// Open and in-progress first, then the rest, newest first within each.
const byLive=list=>list.slice().sort((a,b)=>(isLive(b)-isLive(a))||(b.created-a.created));
const withSubs=list=>{const ids=new Set(list.map(t=>t.id));return byLive(list.filter(t=>!t.parent||!ids.has(t.parent))).map(t=>taskRow(t,false)+byLive(list.filter(k=>k.parent===t.id)).map(k=>taskRow(k,true)).join('')).join('')};
// The board's layout, rows and open cards are this browser's own; storage can be missing (a private window), so every use is guarded.
const pref=(k,d)=>{try{return localStorage.getItem('peerlink.'+k)??d}catch{return d}};
var aLayout=pref('alayout','list');
// fold-state:begin. Which spaces and machines are folded, and which machines show: this browser's own, kept across
// refreshes and reloads. Nothing here touches the page, so test_webui_folds.py runs this block in node.
const FOLD_KEY='peerlink.collapsed';
// Folded headers by key, "space:<name>" or "machine:<host>" ("machine:@<host>" for another machine's): {key: 1}.
function loadFolds(){try{const o=JSON.parse(localStorage.getItem(FOLD_KEY)||'{}');return o&&typeof o==='object'&&!Array.isArray(o)?o:{}}catch(e){return {}}}
function setFolds(keys,on){const o=loadFolds();for(const k of keys){if(on)o[k]=1;else delete o[k]}
  try{Object.keys(o).length?localStorage.setItem(FOLD_KEY,JSON.stringify(o)):localStorage.removeItem(FOLD_KEY)}catch(e){}return o}
function toggleFold(k){const on=!loadFolds()[k];setFolds([k],on);return on}
// The machines agents run on: this one first (even with no agent), then the others by name, each with its agents.
function machinesOf(peers,here){const by=new Map([['',{host:here,local:true,peers:[]}]]);
  for(const x of peers){const k=x.remote?'@'+(x.host||x.remote):'';if(!by.has(k))by.set(k,{host:x.host||x.remote,local:false,peers:[]});by.get(k).peers.push(x)}
  return [...by.values()].sort((a,b)=>(b.local-a.local)||a.host.localeCompare(b.host))}
// The filter in force: all, here, others, or host:<name> while that machine is one of two or more others.
// With no other machine there is nothing to filter; a machine that's gone falls back to all the others.
function machineFilter(want,machines){const others=machines.filter(m=>!m.local);want=String(want||'all');
  if(!others.length)return 'all';
  if(want==='here'||want==='others')return want;
  if(want.startsWith('host:'))return others.length>1&&others.some(m=>'host:'+m.host===want)?want:'others';
  return 'all'}
function machineShows(m,f){return f==='all'||(f==='here'?m.local:f==='others'?!m.local:!m.local&&'host:'+m.host===f)}
// fold-state:end
var aMachine=pref('amachine','all'),foldKeys=new Set();
const CHEV='<svg class="chev" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';
// A header's toggle: a button saying whether its group is open, for a click, Enter or Space.
const foldBtn=(key,open,what,inner)=>`<button type="button" class="fold" data-fold="${esc(key)}" aria-expanded="${open}" title="${open?'Collapse':'Expand'} ${esc(what)}">${CHEV}${inner}</button>`;
// What a folded space's header adds: who leads it and how many are working.
const foldInfo=(lead,busy)=>`${lead?` <span class="small finfo">lead ${esc(lead)}</span>`:''}${busy?` <span class="small finfo busyn">${busy} busy</span>`:''}`;
document.addEventListener('click',e=>{const b=e.target.closest('#peers [data-fold]');if(!b)return;e.preventDefault();toggleFold(b.dataset.fold);refresh(true,lastSnap||undefined)});
// Collapse all folds every space (machines stay open, so each one's spaces show as headers); Expand all opens everything.
document.addEventListener('click',e=>{const b=e.target.closest('[data-foldall]');if(!b)return;
  if(b.dataset.foldall==='1')setFolds([...foldKeys].filter(k=>k.startsWith('space:')),true);else setFolds(Object.keys(loadFolds()),false);refresh(true,lastSnap||undefined)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-amachine]');if(!b)return;aMachine=b.dataset.amachine;try{localStorage.setItem('peerlink.amachine',aMachine)}catch{};refresh(true,lastSnap||undefined)});
// Out of its space, whatever its folder's is: it joins the agents in no space.
// Moving an agent that leads its space hands the lead on, and agents sharing a folder look alike: say which one moves.
const sureToMove=(d,to)=>{const lead=d.lead,where=to&&to!=='unassigned'?`to ${to}`:'out of every space';
  return ask(lead?`Move ${d.who} ${where}? It leads ${lead}: another agent will lead it instead, and ${d.who} loses its peers there.`:`Move ${d.who} (${d.folder||d.cwd}) ${where}? Other agents in its folder stay where they are.`)};
document.addEventListener('click',async e=>{const b=e.target.closest('[data-unassign]');if(!b)return;e.preventDefault();
  if(!await sureToMove(b.dataset,'unassigned'))return;
  const r=await post('/api/folders/space',{id:b.dataset.unassign,space:'unassigned'});if(r.error)tell(r.error);editing=false;lastPanel='';refresh(true)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-alayout]');if(!b)return;aLayout=b.dataset.alayout;try{localStorage.setItem('peerlink.alayout',aLayout)}catch{};show();refresh(true)});
const keep=(k,v)=>{try{localStorage.setItem('peerlink.'+k,v)}catch{}};
let tLayout=pref('tlayout','board'),dragging=null;const openCards=new Set();
$('#tgroup').value=pref('tgroup','');
const COLS=[['open','Open'],['in_progress','In progress'],['done','Done'],['failed','Failed'],['cancelled','Cancelled']];
// What a drop on a column does: only what the web UI could already do. The owner's own statuses are never set from here.
const dropAction=(t,col)=>col==='cancelled'&&isLive(t)?'cancelled':col==='open'&&!isLive(t)?'open':'';
const reqName=t=>t.requester?.name||'?';
function taskCard(t){const kids=allTasks.filter(x=>x.parent===t.id),done=kids.filter(k=>k.status==='done').length;
  return `<div class="tcard${openCards.has(t.id)?' open':''}" draggable="true" data-task="${esc(t.id)}" data-st="${esc(t.status)}" tabindex="0" aria-label="${esc(t.title)}, ${TSTATE[t.status]}, owner ${esc(t.owner)}">
    <div class="tt">${esc(t.title)}</div>
    <div class="meta by"><span><b>${esc(t.owner)}</b>, asked by ${esc(reqName(t))}</span><span class="age" title="${new Date(t.created*1000).toLocaleString()}">${ago(t.created)}</span></div>
    ${t.parent?`<div class="meta">↳ part of ${esc(t.parent)}</div>`:''}${t.blocked&&isLive(t)?`<div class="meta" style="color:var(--warn)">blocked</div>`:''}
    ${kids.length?`<div class="meta">${done} of ${kids.length} subtasks done</div><div class="bar"><i style="width:${Math.round(100*done/kids.length)}%"></i></div>`:''}
    <div class="more">${t.space?`<div class="meta">${esc(t.id)}, ${esc(t.space)}</div>`:`<div class="meta">${esc(t.id)}</div>`}${t.note?`<div class="note md">${md(t.note)}</div>`:''}${taskLog(t)}
    <div class="tact">${isLive(t)?'<button class="ghost small" data-tact="cancelled">Cancel</button>':'<button class="ghost small" data-tact="open">Reopen</button>'}${agentSelect('','data-treassign','Reassign to…')}</div></div></div>`}
function board(list){const shut=!openCards.has('col:cancelled');
  return `<div class="board">${COLS.map(([k,label])=>{const cards=list.filter(t=>t.status===k).sort((a,b)=>b.created-a.created);
    return `<div class="col${k==='cancelled'?' shut'+(shut?'':' open'):''}" data-col="${k}"><div class="col-h">${k==='cancelled'?`<button data-tcol="cancelled" aria-expanded="${!shut}">${shut?'▸':'▾'} ${label}</button>`:label}<span>${cards.length}</span></div>${cards.map(taskCard).join('')||(k==='cancelled'?'':'<div class="none">None</div>')}</div>`}).join('')}</div>`}
function renderTasks(){
  const opts=(el,all,vals)=>{const keep=el.value;el.innerHTML=`<option value="">${all}</option>`+vals.map(n=>`<option ${n===keep?'selected':''}>${esc(n)}</option>`).join('')};
  opts($('#towner'),'Everyone',[...new Set(allTasks.map(t=>t.owner))].sort());
  opts($('#treq'),'Anyone',[...new Set(allTasks.map(reqName))].sort());
  opts($('#tspace'),'All spaces',[...new Set(allTasks.map(t=>t.space).filter(Boolean))].sort());
  const st=$('#tstatus').value,ow=$('#towner').value,rq=$('#treq').value,sp=$('#tspace').value,grp=$('#tgroup').value;
  const picked=allTasks.filter(t=>(!ow||t.owner===ow)&&(!rq||reqName(t)===rq)&&(!sp||t.space===sp));
  $('#n-tasks').textContent=allTasks.filter(isLive).length||'';
  document.querySelectorAll('[data-tlayout]').forEach(b=>{b.classList.toggle('on',b.dataset.tlayout===tLayout);b.setAttribute('aria-pressed',b.dataset.tlayout===tLayout)});
  $('#tstatusw').hidden=tLayout!=='list';$('#tgroupw').hidden=tLayout!=='board';
  // Never redraw under an open reassign menu or a card being dragged.
  if(dragging||document.activeElement?.matches?.('#tasklist [data-treassign]'))return;
  const none=`<div class="empty">${allTasks.length?'No tasks match.':'No tasks yet.'}</div>`;
  if(tLayout==='list'){$('#tasklist').innerHTML=withSubs(picked.filter(t=>st==='live'?isLive(t):!st||t.status===st))||none;return}
  if(!picked.length){$('#tasklist').innerHTML=none;return}
  const key=grp==='space'?t=>t.space||'no space':grp==='owner'?t=>t.owner:null;
  $('#tasklist').innerHTML=key?[...new Set(picked.map(key))].sort().map(g=>`<div class="lane-h">${esc(g)}</div>${board(picked.filter(t=>key(t)===g))}`).join(''):board(picked)}
// A board card opens in place to show its note and the same buttons as a list row, so nothing needs a drag.
document.addEventListener('click',e=>{const h=e.target.closest('[data-tcol]');if(h){const k='col:'+h.dataset.tcol;openCards.has(k)?openCards.delete(k):openCards.add(k);renderTasks();return}
  const c=e.target.closest('.tcard');if(!c||e.target.closest('.tact'))return;
  openCards.has(c.dataset.task)?openCards.delete(c.dataset.task):openCards.add(c.dataset.task);c.classList.toggle('open')});
document.addEventListener('keydown',e=>{const c=e.target.closest?.('.tcard');if(c&&e.target===c&&(e.key==='Enter'||e.key===' ')){e.preventDefault();c.click()}});
document.addEventListener('click',e=>{const b=e.target.closest('[data-tlayout]');if(!b)return;tLayout=b.dataset.tlayout;keep('tlayout',tLayout);renderTasks()});
// Dragging: the columns and agents a card may go to light up; anything else refuses the drop.
document.addEventListener('dragstart',e=>{const c=e.target.closest?.('.tcard');if(!c)return;
  dragging=allTasks.find(t=>t.id===c.dataset.task);if(!dragging)return;c.classList.add('dragging');e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',dragging.id);
  document.querySelectorAll('.col').forEach(col=>col.classList.toggle('can',!!dropAction(dragging,col.dataset.col)));
  const agents=agentFolders().filter(a=>a.cwd!==dragging.owner_cwd);
  $('#tdrop').innerHTML=agents.length?'Hand it to: '+agents.map(a=>`<span class="agent" data-dropcwd="${esc(a.cwd)}">${esc(a.name)}</span>`).join(''):'';$('#tdrop').classList.toggle('on',agents.length>0)});
const target=e=>{if(!dragging)return null;const a=e.target.closest?.('[data-dropcwd]');if(a)return a;const col=e.target.closest?.('.col');return col&&dropAction(dragging,col.dataset.col)?col:null};
document.addEventListener('dragover',e=>{const t=target(e);document.querySelectorAll('.over').forEach(x=>x!==t&&x.classList.remove('over'));if(!t)return;e.preventDefault();t.classList.add('over')});
document.addEventListener('dragend',()=>{dragging=null;$('#tdrop').classList.remove('on');document.querySelectorAll('.can,.over,.dragging').forEach(x=>x.classList.remove('can','over','dragging'));renderTasks()});
document.addEventListener('drop',async e=>{const t=target(e),task=dragging;if(!t||!task)return;e.preventDefault();dragging=null;
  let body;
  if(t.dataset.dropcwd){if(!await ask(`Hand task ${task.id} to ${t.textContent}? ${task.owner} is told to stop.`))return;body={owner:t.dataset.dropcwd}}
  else{const st=dropAction(task,t.dataset.col);if(st==='cancelled'&&!await ask(`Cancel task ${task.id}? Its owner is told to stop.`))return;body={status:st}}
  // expect: refused if the owner changed the task since the board was drawn, so its own update is never overridden.
  const r=await post('/api/tasks/'+encodeURIComponent(task.id),{...body,expect:task.status});if(r.error)tell(r.error);refresh(true)});
function panelTasks(x){
  const mine=allTasks.filter(t=>t.owner_cwd&&t.owner_cwd===x.cwd),asked=allTasks.filter(t=>t.requester?.id===x.id||(x.cwd&&t.requester?.cwd===x.cwd));
  const sec=(title,list,none)=>`<div class="k small">${title}</div>${list.length?byLive(list).map(t=>taskRow(t,false)).join(''):`<div class="small mut">${none}</div>`}`;
  // Its schedules: named for it, or for its folder with no agent named.
  const sched=allSched.filter(c=>(c.status==='active'||c.status==='pending')&&(c.goes_to?c.goes_to===x.name:c.folder===x.cwd));
  const srow=c=>`<div class="small" style="margin:4px 0"><b>${esc(c.id)}</b> ${esc(c.when_text)}${c.agent?'':' <span class="mut">(its folder)</span>'}: ${esc(c.prompt.length>120?c.prompt.slice(0,119)+'…':c.prompt)}${c.status==='pending'?` <span class="mut">waiting for your approval</span> <button class="ghost small" data-schedok="${esc(c.id)}" data-act="approve">Approve</button><button class="ghost small" data-schedok="${esc(c.id)}" data-act="deny">Deny</button>`:''}</div>`;
  return `<div class="ptasks">${sec('Owns',mine,'No tasks for this agent.')}${sec('Asked for',asked,'It hasn\'t handed out any tasks.')}<div class="k small">Schedules</div>${sched.length?sched.map(srow).join(''):'<div class="small mut">None. Add one on the Schedules page.</div>'}</div>`}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-ptab],[data-tact]');if(!b)return;
  if(b.dataset.ptab){panelTab=b.dataset.ptab;editing=false;refresh(true);return}
  const id=b.closest('[data-task]').dataset.task,was=allTasks.find(t=>t.id===id)?.status;
  if(b.dataset.tact==='cancelled'&&!await ask(`Cancel task ${id}? Its owner is told to stop.`))return;
  const r=await post('/api/tasks/'+encodeURIComponent(id),{status:b.dataset.tact,expect:was});if(r.error)tell(r.error);refresh(true)});
document.addEventListener('change',async e=>{const t=e.target;
  if(['tstatus','towner','treq','tspace','tgroup'].includes(t.id)){if(t.id==='tgroup')keep('tgroup',t.value);renderTasks();return}
  if(t.dataset.treassign!==undefined&&t.value){const id=t.closest('[data-task]').dataset.task;
    const r=await post('/api/tasks/'+encodeURIComponent(id),{owner:t.value});if(r.error)tell(r.error);t.blur();refresh(true)}});
// You, to an agent or a space's lead, from the panel's message box or the Tasks page's New task form.
// The panel's note outlives the redraw a send causes.
let sentNote={};
document.addEventListener('submit',async e=>{const f=e.target;if(f.id!=='msgform'&&f.id!=='newtask')return;e.preventDefault();
  const text=f.elements.text.value.trim(),out=f.id==='msgform'?$('#sendmsg'):$('#newtaskmsg');if(!text)return;
  const body=f.id==='msgform'?{to:f.dataset.to,text,kind:f.elements.astask.checked?'task':'message'}:{to:f.elements.to.value,text,kind:'task'};
  const r=await post('/api/web/send',body);
  const note=r.error||`Sent to ${r.to}${r.task?` as task ${r.task}`:''}.`;
  if(f.id==='msgform'){sentNote={to:body.to,text:note,err:!!r.error};setTimeout(()=>{if(sentNote.text===note){sentNote={};refresh(true,lastSnap||undefined)}},4000)}
  if(r.error){out.className='small err';out.textContent=r.error;return}
  f.elements.text.value='';editing=false;out.className='small ok';out.textContent=note;
  if(f.id==='newtask')setTimeout(()=>{f.hidden=true;out.textContent=''},1500);refresh(true)});
document.addEventListener('click',e=>{const b=e.target.closest('[data-newtask]');if(!b)return;const f=$('#newtask');f.hidden=!f.hidden;if(f.hidden)return;
  // Agents by name, and each space that has a lead, which hands the work on.
  const spaces=Object.entries(leadOf).filter(([n])=>n!=='default').sort();
  f.elements.to.innerHTML=`<option value="">Choose who it's for…</option>`+(spaces.length?`<optgroup label="A space's lead">${spaces.map(([n,l])=>`<option value="space:${esc(n)}">${esc(n)} (lead: ${esc(l.name)}${l.live?'':', offline'})</option>`).join('')}</optgroup>`:'')
    +`<optgroup label="An agent">${livePeers.filter(x=>!x.remote).sort((a,b)=>a.name.localeCompare(b.name)).map(x=>`<option value="${esc(x.id)}">${esc(x.name)}, ${esc(x.space||'default')}</option>`).join('')}</optgroup>`;
  f.elements.text.focus()});
document.addEventListener('click',async e=>{const b=e.target.closest('[data-copy]');if(!b)return;e.stopPropagation();
  try{await navigator.clipboard.writeText(b.dataset.copy);b.textContent='Copied'}catch{b.textContent='Copy failed'}setTimeout(()=>{b.textContent='Copy'},1200)});
document.addEventListener('input',e=>{if(e.target.closest('#agentform,#msgform'))editing=true;
  if(e.target.id==='asearch'&&lastSnap)refresh(true,lastSnap);if(e.target.id==='msgq')renderMessages(lastMsgs)});
document.addEventListener('change',e=>{if(e.target.closest('#agentform,#msgform'))editing=true});
// Save applies only what changed, in one go, and says what happened. Details and Controls each show part of the
// agent's settings in this one form, so a field the open tab doesn't show is left alone.
document.addEventListener('submit',async e=>{if(e.target.id!=='agentform')return;e.preventDefault();
  const f=e.target,d=f.dataset,id=d.id,msg=$('#agentmsg'),has=n=>!!f.elements[n],v=n=>f.elements[n].value.trim();
  const patch={},errs=[];
  if(has('nickname')&&v('nickname')!==d.nick)patch.nickname=v('nickname');
  if(has('wake')&&f.elements.wake.value!==d.wake)patch.auto_wake=f.elements.wake.value==='default'?null:f.elements.wake.value==='on';
  if(has('muted')&&f.elements.muted.checked!==!!d.muted)patch.muted=f.elements.muted.checked;
  if(has('auto_approve')&&!f.elements.auto_approve.disabled&&f.elements.auto_approve.checked!==!!d.auto)patch.auto_approve=f.elements.auto_approve.checked;
  if(has('role')&&v('role')!==d.role)patch.role=v('role');
  msg.className='small';msg.textContent='Saving…';
  if(Object.keys(patch).length){const r=await post(`/api/sessions/${encodeURIComponent(id)}/config`,patch);if(r.error)errs.push(r.error);else cfg.sessions=r.sessions}
  if(has('space')&&v('space')!==d.space&&!await sureToMove(d,v('space')||'its folder\'s space')){msg.textContent='Not saved';return}
  if(has('space')&&v('space')!==d.space){const r=await post('/api/folders/space',{cwd:d.cwd,id,space:v('space')});if(r.error)errs.push(r.error)}
  const also=has('also')?v('also').split(',').map(t=>t.trim()).filter(Boolean):[];
  if(has('also')&&also.join(', ')!==d.also){const r=await post('/api/members',{cwd:d.cwd,id,spaces:also});if(r.error)errs.push(r.error)}
  const links=has('links')?v('links').split(',').map(t=>t.trim()).filter(Boolean):[];
  if(has('links')&&links.join(', ')!==d.links){const r=await post('/api/links',{id,names:links});if(r.error)errs.push(r.error)}
  editing=false;lastPanel='';await refresh(true);
  const m2=$('#agentmsg');if(m2){m2.className='small '+(errs.length?'err':'ok');m2.textContent=errs.length?errs.join(' '):'Saved'}});
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t)return;
  if(t.dataset.delagent){if(!await ask(`Delete ${t.dataset.name}? Its settings and the spaces you set for it go; messages queued for it wait for its folder's next agent.`))return;
    const r=await post(`/api/agents/${encodeURIComponent(t.dataset.delagent)}/delete`);if(r.error)tell(r.error);refresh(true);return}
  if(t.dataset.delspace){const n=t.dataset.delspace;if(!await ask(`Delete the ${n} space? Its agents go back to their .peerlink space or unassigned, and spaces inside it move to the top.`))return;
    const r=await post(`/api/spaces/${encodeURIComponent(n)}/delete`);
    // This page's copy of the settings forgets the space too, as the daemon's did, so its box goes at once.
    if(!r.error)for(const k of ['folder_spaces','space_parents','agent_spaces']){const m=cfg[k]||{};delete m[n];for(const x in m)if(m[x]===n)delete m[x]}
    if(r.error)tell(r.error);
    else if(r.still_in_files.length){const f=r.still_in_files;tell(`Deleted. The .peerlink in ${f.join(', ')} still name${f.length===1?'s':''} ${n}, so the agents there stay in it until you change ${f.length===1?'that file':'those files'}.`)};refresh(true);return}
  if(t.dataset.sel!==undefined){sel=sel===t.dataset.sel?'':t.dataset.sel;editing=false;refresh(true);return}
  if(t.dataset.close!==undefined){sel='';editing=false;refresh(true);return}
  const act=t.dataset.act;if(!act)return;
  if(act==='unpair'&&await ask(`Unpair ${t.dataset.name}? It has to pair again, with you there, to act as you.`)){await api('/api/owner/devices/'+encodeURIComponent(t.dataset.pair),{method:'DELETE'});pairedAt=0;loadPaired()}
  if(act==='logout'){await post('/api/web/logout');location.reload()}
  if(act==='logout-all'&&await ask('Sign out every browser, including this one?')){await post('/api/web/logout',{all:true});location.reload()}
  if(act==='rotate'&&await ask('Rotate the key? Every browser is signed out; agents pick up the new key by themselves.')){await post('/api/key/rotate');location.reload()}
  if(act==='clean'){const parts=[...document.querySelectorAll('[data-clean]:checked')].map(c=>c.dataset.clean);
    if(!parts.length){$('#ctlmsg').textContent='Tick what to clear first.';return}
    if(!await ask(`Clear ${parts.join(', ')}? Rules and running agents stay; the files are backed up first.`,{ok:'Clear'}))return;
    const r=await post('/api/clean',{parts});
    $('#ctlmsg').textContent=r.error?'Not cleared: '+r.error:'Cleared '+Object.entries(r.cleared).map(([k,v])=>`${k} (${v})`).join(', ')+'. Backup: '+r.backup;
    document.querySelectorAll('[data-clean]').forEach(c=>c.checked=false);refresh(true);return}
  if(act==='herdrmods'||act==='herdrmodsanyway'){const src=$('#hms').value.trim(),anyway=act==='herdrmodsanyway',m=$('#hmmsg');m.textContent=anyway?'Pulling and installing…':'Updating and installing…';
    const r=await post('/api/herdr/install-mods',{source:src,pull_anyway:anyway}),p=r.pull,pl=n=>`${n} new commit${n===1?'':'s'}`;
    const pulled=!p?'':p.pulled?`Pulled ${pl(p.commits)} from ${p.upstream}${p.from_version&&p.to_version&&p.from_version!==p.to_version?` (version ${p.from_version} → ${p.to_version})`:` (${p.from} → ${p.to})`}. `:p.why?`Not pulled: ${p.why}. `:p.fetched?'Already the latest from git. ':'';
    m.textContent=pulled+(r.error?'Not installed: '+r.error:(r.copied.length?`Installed ${r.before&&r.installed&&modsVer(r.before)!==modsVer(r.installed)?modsVer(r.before)+' → '+modsVer(r.installed)+', ':r.installed?modsVer(r.installed)+', ':''}${r.copied.length} file${r.copied.length===1?'':'s'} copied, ${r.unchanged} unchanged.`:`${(r.layout_upgrades||[]).length?'No mod files changed':'Already up to date'}${r.installed?' at '+modsVer(r.installed):''} (${r.unchanged} files).`)+(r.backup?' Replaced files are in '+r.backup+'.':'')+(r.layouts_kept.length?` Your own ${r.layouts_kept.join(', ')} was kept.`:'')+((r.home_skipped||[]).length?` Not copied to your home (only .herdr-* folders go there): ${r.home_skipped.join(', ')}.`:'')+((r.layout_upgrades||[]).length?` Layout upgrades: ${r.layout_upgrades.join(', ')} (restart the herdr app to see them).`:'')+((r.layout_notes||[]).length?` ${r.layout_notes.join('. ')}.`:'')+(!r.installed&&r.version?` Source version ${r.version}.`:'')+(!p&&r.clone_differs?` Your mods folder isn't at origin/${r.clone.branch} (${r.clone.head} vs ${r.clone.origin} as last fetched): pull it to get the newest.`:''));
    if(p&&p.can_pull_anyway){const b=document.createElement('button');b.type='button';b.className='ghost';b.dataset.act='herdrmodsanyway';b.textContent='Pull anyway';b.style.marginLeft='8px';m.append(' ',b)}
    loadHerdrMods();setTimeout(loadHerdrMods,4000);return}
  if(act==='voiceinstall'){$('#vmsg').textContent='Installing…';const r=await post('/api/voice/install',{});
    if(r.error){$('#vmsg').textContent='Not installed: '+r.error;return}loadVoice();return}
  if(act==='restart'){await post('/api/restart');$('#ctlmsg').textContent='Restarting…';setTimeout(()=>location.reload(),2500)}});
// -- Discord: the setup walkthrough and the channel-to-agent mapping --------
let dState=null,dGuilds=null,dDraft=null,dBusy=false;
const agentFolders=()=>{const m=new Map();for(const p of livePeers)if(!p.remote&&!m.has(p.cwd))m.set(p.cwd,{cwd:p.cwd,name:p.name,space:p.space});return [...m.values()].sort((a,b)=>a.name.localeCompare(b.name))};
const folderLabel=cwd=>{const a=agentFolders().find(x=>x.cwd===cwd);return a?`${a.name}, ${a.space}`:`${(cfg.folder_names||{})[cwd]||cwd.split(/[\\/]/).filter(Boolean).pop()||cwd} (not running)`};
// A channel maps agents by folder and name, so where several share a folder each is its own pick.
const liveAgents=()=>{const m=new Map();for(const p of livePeers)if(!p.remote&&!m.has(p.cwd+'\t'+p.name))m.set(p.cwd+'\t'+p.name,{cwd:p.cwd,name:p.name,space:p.space});return [...m.values()].sort((a,b)=>a.name.localeCompare(b.name))};
const entryLabel=e=>{if(!e.name)return folderLabel(e.cwd);const a=liveAgents().find(x=>x.cwd===e.cwd&&x.name.toLowerCase()===e.name.toLowerCase());return a?`${a.name}, ${a.space}`:`${e.name} (not running)`};
function entrySelect(attrs,placeholder){return `<select ${attrs}><option value="">${placeholder}</option>${liveAgents().map(o=>`<option value="${esc(o.cwd+'\t'+o.name)}">${esc(o.name+', '+o.space)}</option>`).join('')}</select>`}
function agentSelect(val,attrs,placeholder){const opts=agentFolders();const extra=val&&!opts.some(o=>o.cwd===val)?[{cwd:val}]:[];
  return `<select ${attrs}><option value="">${placeholder}</option>${[...opts,...extra].map(o=>`<option value="${esc(o.cwd)}" ${o.cwd===val?'selected':''}>${esc(folderLabel(o.cwd))}</option>`).join('')}</select>`}
function channelSelect(val,attrs,skip){const gs=dGuilds||[];
  return `<select ${attrs}><option value="">Pick a channel…</option>${gs.map(g=>`<optgroup label="${esc(g.name)}">${g.channels.filter(c=>!skip||!skip.has(c.id)).map(c=>`<option value="${esc(c.id)}" ${c.id===val?'selected':''}>${OTHER(g)?'':'#'}${esc(c.name)}</option>`).join('')}</optgroup>`).join('')}</select>`}
const chanName=id=>{for(const g of dGuilds||[])for(const c of g.channels)if(c.id===id)return (OTHER(g)?'':'#')+c.name;return 'channel '+id};
async function loadDiscord(check){
  dState=await api('/api/discord'+(check?'?check=1':''));
  if(dGuilds===null){const r=await api('/api/discord/channels');dGuilds=r.guilds||[]}
  if(!dDraft)dDraft={routes:JSON.parse(JSON.stringify(dState.routes||[])),dm:dState.dm||''};
  renderDiscord()}
const DISCORD_LOGO='<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M20.317 4.37a19.79 19.79 0 0 0-4.885-1.515.074.074 0 0 0-.079.037c-.21.375-.444.865-.608 1.25a18.27 18.27 0 0 0-5.487 0 12.64 12.64 0 0 0-.617-1.25.077.077 0 0 0-.079-.037A19.74 19.74 0 0 0 3.677 4.37a.07.07 0 0 0-.032.028C.533 9.046-.32 13.58.099 18.058a.082.082 0 0 0 .031.056 19.9 19.9 0 0 0 5.993 3.03.078.078 0 0 0 .084-.028c.462-.63.874-1.295 1.226-1.994a.076.076 0 0 0-.041-.106 13.1 13.1 0 0 1-1.872-.892.077.077 0 0 1-.008-.128c.126-.094.252-.192.372-.291a.074.074 0 0 1 .078-.01c3.928 1.793 8.18 1.793 12.062 0a.074.074 0 0 1 .078.009c.12.099.246.198.373.292a.077.077 0 0 1-.007.128 12.3 12.3 0 0 1-1.873.891.077.077 0 0 0-.041.107c.36.698.772 1.363 1.225 1.993a.076.076 0 0 0 .084.029 19.84 19.84 0 0 0 6.002-3.03.077.077 0 0 0 .032-.054c.5-5.177-.838-9.674-3.549-13.66a.061.061 0 0 0-.031-.03zM8.02 15.331c-1.183 0-2.157-1.086-2.157-2.42 0-1.333.956-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.419 0 1.333-.956 2.419-2.157 2.419zm7.975 0c-1.183 0-2.157-1.086-2.157-2.42 0-1.333.955-2.418 2.157-2.418 1.21 0 2.176 1.095 2.157 2.419 0 1.333-.946 2.419-2.157 2.419z"/></svg>',TG_LOGO='<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M4.6 11.6l13.1-5.05c.6-.22 1.13.15.93 1.06l-2.23 10.5c-.17.75-.6.93-1.23.58l-3.4-2.5-1.64 1.58c-.18.18-.33.33-.68.33l.24-3.46 6.3-5.69c.27-.24-.06-.38-.43-.14l-7.78 4.9-3.35-1.05c-.73-.23-.74-.73.15-1.07z"/></svg>';
// The Channels page's panels: open by default when there's something to do; your own opening or closing one sticks.
const panelSet=new Set();
function panels(want){for(const [id,open] of Object.entries(want)){const el=document.getElementById(id);if(!el||panelSet.has(id))continue;panelSet.add(id);
  let saved=null;try{saved=localStorage.getItem('pl.panel.'+id)}catch(e){}
  el.open=saved===null?open:saved==='1';el.addEventListener('toggle',()=>{try{localStorage.setItem('pl.panel.'+id,el.open?'1':'0')}catch(e){}})}}
const platState=(configured,state,label,user,error)=>!configured?'<span class="pill">Not set up</span>'
  :`<span class="dstate"><span class="dot ${state==='online'?'':'busy'}"></span><b>${esc(label)}</b>${user?` <span class="mut">as ${esc(user)}</span>`:''}${error?`, <span class="err">${esc(error)}</span>`:''}</span>`;
function renderDiscord(){if(!dState)return;const d=dState,invited=(dGuilds||[]).some(g=>!OTHER(g)),mapped=(d.routes||[]).some(r=>(r.agents||[]).length);
  const tgChats=(dGuilds||[]).some(g=>OTHER(g)&&g.channels.length);
  $('#n-discord').textContent=d.state==='online'?'on':'';
  const label={online:'Online',connecting:'Connecting…',error:'Error',off:'Turned off',unconfigured:'Not set up'}[d.state]||d.state;
  $('#dstatus').innerHTML=platState(d.configured,d.state,label,d.user,d.error);
  const nmap=(d.routes||[]).filter(r=>(r.agents||[]).length).length;$('#mapstatus').innerHTML=nmap?`<span class="pill">${nmap} mapped</span>`:'';
  panels({pdiscord:!d.configured||d.state==='error',pmap:true,popts:false});
  $('#dstep1').classList.toggle('done',d.configured);$('#dstep2').classList.toggle('done',d.configured&&invited);$('#dstep3').classList.toggle('done',(d.routes||[]).some(r=>platOf(r.channel_id)==='discord'&&(r.agents||[]).length));
  $('#tstep3').classList.toggle('done',(d.routes||[]).some(r=>r.channel_id.startsWith('tg:')&&(r.agents||[]).length));
  $('#sstep3').classList.toggle('done',(d.routes||[]).some(r=>r.channel_id.startsWith('slack:')&&(r.agents||[]).length));
  $('#mstep2').classList.toggle('done',(d.routes||[]).some(r=>r.channel_id.startsWith('teams:')&&(r.agents||[]).length));
  $('#dstep1b').innerHTML=d.configured?`<p class="meta">Token <span class="mono">${esc(d.token_hint)}</span> saved. <button class="ghost small" data-dact="forget">Disconnect</button></p>`
   :`<p class="meta">On the <a href="https://discord.com/developers/applications" target="_blank" rel="noreferrer">Developer Portal ↗</a>, click <b>New Application</b> and give it a name. Open <b>Bot</b>, click <b>Reset Token</b>, and copy it. Optional: on the same page, turn on <b>Message Content Intent</b> so you can talk to it without @mentioning it every time.</p>
     <form class="addline" id="dtoken"><input type="password" class="mono grow" autocomplete="off" spellcheck="false" placeholder="Bot token" name="token"><button type="submit" ${dBusy?'disabled':''}>${dBusy?'Checking…':'Connect'}</button></form><p class="small err" id="dtokerr"></p>`;
  $('#dstep2b').innerHTML=!d.configured?'':`<p class="meta">${invited?`In ${dGuilds.filter(g=>!OTHER(g)).map(g=>esc(g.name)).join(', ')}. `:`Pick your server on Discord's page, then come back here. This step completes on its own. `}
    ${d.invite_url?`<a href="${esc(d.invite_url)}" target="_blank" rel="noreferrer">${invited?'Invite to another server ↗':'<button>Invite the bot ↗</button>'}</a>`:''}</p>`;
  // What only Discord has stays in its own panel: whether it reads every message, who and which bots can talk, on or off.
  const reading=d.reads_messages?`<p class="meta">Everything you write in a mapped channel goes to every agent that receives there. No @mention needed.</p>`
    :d.message_content_switch?`<p class="meta">The Message Content switch is on in Discord, but the bot connected before it was. <button class="ghost small" data-dact="reconnect">Reconnect now</button></p>`
    :`<p class="meta">${d.message_content_switch===false?'<b>Discord says the Message Content switch is off.</b> ':''}@mention the bot each time, or DM it. To talk without @mentioning, turn on <b>Message Content Intent</b> on the <a href="${d.app_id?`https://discord.com/developers/applications/${esc(d.app_id)}/bot`:'https://discord.com/developers/applications'}" target="_blank" rel="noreferrer">Bot page ↗</a> (under Privileged Gateway Intents) and save. <button class="ghost small" data-dact="check">I turned it on</button></p>`;
  const extra=$('#dextra');if(extra&&!extra.contains(document.activeElement))extra.innerHTML=!d.configured?'':`<h2>Messages</h2>${reading}
    <h2>People who can talk to agents</h2>
    <p class="meta">Only you can, as the bot's owner (or its team's members). Add other people's user IDs here, separated by commas: they can then message agents and answer buttons as you do. To find one, turn on Developer Mode in Discord, right-click the person and choose Copy User ID.</p>
    <div class="addline"><input id="dusers" class="mono" placeholder="e.g. 1562000000000000000" value="${esc((d.allowed_users||[]).join(', '))}" data-dusers style="flex:1;min-width:0"></div>
    <h2>Bots that can post to agents</h2>
    <p class="meta">Other bots are ignored unless listed here. Add their user IDs, separated by commas. To find one, turn on Developer Mode in Discord, right-click the bot and choose Copy User ID. List only bots you control.</p>
    <div class="addline"><input id="dbots" class="mono" placeholder="e.g. 1562000000000000000" value="${esc((d.trusted_bots||[]).join(', '))}" data-dbots style="flex:1;min-width:0"></div>
    <h2>Bot</h2>
    <label class="check"><input type="checkbox" data-dact="enabled" ${d.enabled?'checked':''}> Bot running</label>`;
  if(!(d.configured&&invited)&&!tgChats){$('#dstep3b').innerHTML='<p class="meta">Set up Discord, Telegram, Slack, Teams or Agents above; the channels and chats its bot can see are mapped to agents here.</p>';$('#dmore').innerHTML='';return}
  // A mapped channel is a card: its name, then its agents as chips you toggle. Every change saves at once.
  const online=id=>({telegram:tState,slack:sState,teams:mState,agents:aState,discord:d}[platOf(id)]||{}).state==='online';
  const taken=new Set(dDraft.routes.map(r=>r.channel_id).filter(Boolean));
  const rows=dDraft.routes.map((r,i)=>`<div class="mrow">
    <div class="mhead">${r.channel_id?`${platLogo(r.channel_id)}<span class="mname">${esc(chanName(r.channel_id))}</span>
      <button class="ghost small" data-dtest="${esc(r.channel_id)}" ${online(r.channel_id)?'':'disabled'}>Send a test</button>`
      :channelSelect('',`data-droute="${i}" data-dfield="channel_id"`,taken)}
      <button class="linkbtn" data-dremove="${i}" title="Stop using this channel">Remove</button></div>
    <div class="magents">${(r.agents||[]).map((a,j)=>`<span class="magent"><span class="mn" title="${esc(entryLabel(a))}">${esc(entryLabel(a))}</span>
        <button class="tog" aria-pressed="${!!a.receives}" data-dflag="${i}:${j}:receives" title="Your messages here go to it">Receives</button>
        <button class="tog" aria-pressed="${!!a.sends}" data-dflag="${i}:${j}:sends" title="It can post here">Sends</button>
        <button class="x" title="Take it off this channel" aria-label="Remove ${esc(entryLabel(a))}" data-dunagent="${i}:${j}">✕</button></span>`).join('')}
      ${r.channel_id?entrySelect(`data-daddagent="${i}"`,(r.agents||[]).length?'+ agent':'+ Add an agent'):''}</div>${delegRow(r.channel_id)}</div>`).join('');
  const dg=aState&&aState.delegation,hasAg=dDraft.routes.some(r=>String(r.channel_id).startsWith('agents:'));
  $('#dstep3b').innerHTML=`<p class="meta">Your messages go to every agent that <b>receives</b>; to reach just one, reply to its post or start with its name and a colon: <span class="mono">storefront: how's the build?</span> An agent that <b>sends</b> posts its messages and updates there, and answers you. One that receives without sending reads along quietly and answers only when you name it. Changes save as you make them.</p>
    ${dg&&hasAg?`<div class="dgswitch"><label class="check"><input type="checkbox" data-dgswitch ${dg.switch?'checked':''}> <span><b>Outside agents may pass on your approvals.</b> Only the clients and kinds of work you tick on their mapping below, on ${dg.envs.join(' or ')} only, at most ${dg.per_hour} an hour and ${dg.per_day} a day, ${String(dg.hours[0]).padStart(2,'0')}:00–${dg.hours[1]}:00. Each one is posted to you with <b>Undo + revoke</b>. Off, none counts. Prod, money, secrets and deletions always need you.</span></label>${(dg.never_delegate||[]).length?`<div class="small mut" style="margin:6px 0 0 24px" data-dgnever>Never: ${dg.never_delegate.map(n=>`<span class="mono">${esc(n)}</span>`).join(', ')} <span title="Set from ${esc(dg.seed_file||'')} on this machine, not here">(read-only)</span></div>`:''}</div>`:''}
    <div class="mlist2">${rows||'<div class="mut small">No channels mapped yet.</div>'}</div>
    <div class="addline" style="margin-top:10px"><button class="ghost" data-dact="addroute">+ Map a channel</button><button class="ghost" data-dact="refresh" title="Look for new servers and channels">↻ Refresh channels</button><span class="small" id="dsaved"></span></div>
    ${d.configured?`<div class="addline" style="margin-top:12px"><label class="small mut">Direct messages to the Discord bot go to</label>${agentSelect(dDraft.dm,'data-ddm','Nobody (ignored)')}</div>`:''}
    <p class="small mut" style="margin-top:10px">Start a post with <span class="mono">Task:</span> to hand it over as a task, or <span class="mono">Announcement:</span> to tell the receiving agent's whole space.</p>`;
  $('#dmore').innerHTML=`<h2>Talking to your agents</h2>
    <p class="meta">A reaction on your message shows its progress:</p>
    <div class="legend"><span>👀</span><span>delivered to the agent</span><span>🤔</span><span>thinking</span><span>🛠️</span><span>using tools</span><span>❓</span><span>asked you something</span><span>✅</span><span>answered</span></div>
    <p class="meta" style="margin-top:12px">Agents can message you first, labelled with their name. If an agent isn't running, your message waits up to an hour for it.</p>
    <h2>What agents can send</h2>
    <label class="check"><input type="checkbox" data-dopt="buttons" ${d.buttons?'checked':''}> <span><b>Buttons</b> for choices: tap one and it goes back to the agent as your answer. Off, the choices are a numbered list you reply to.</span></label>
    <label class="check"><input type="checkbox" data-dopt="files_out" ${d.files_out?'checked':''}> <span><b>Files from agents:</b> an agent can attach files from this machine to its messages.</span></label>
    <label class="check"><input type="checkbox" data-dopt="files_in" ${d.files_in?'checked':''}> <span><b>Files to agents:</b> what you attach is saved here, under <span class="mono">~/.peerlink/files</span>, and the agent gets the paths.</span></label>
    <div class="addline" style="margin-top:8px"><label class="small mut" for="dmaxmb">Largest file, either way</label><input id="dmaxmb" type="number" min="1" max="500" step="1" value="${esc(d.max_file_mb)}" style="width:90px" data-dopt="max_file_mb"> <span class="small mut">MB (Discord allows 10 MB without Nitro; Telegram bots get files up to 20 MB)</span></div>`}
document.addEventListener('click',e=>{if(!e.target.closest('[data-stalehide]'))return;const bar=$('#stalebar');
  try{localStorage.setItem('pl.stale.dismissed',bar.dataset.key)}catch(e){}bar.style.display='none'});
document.addEventListener('click',e=>{if(e.target.closest('[data-limresume]'))post('/api/limit/resume',{}).then(()=>refresh(true))});
document.addEventListener('submit',async e=>{if(e.target.id!=='dtoken')return;e.preventDefault();const t=e.target.token.value.trim();if(!t)return;
  dBusy=true;renderDiscord();const r=await api('/api/discord',{method:'PUT',headers:J,body:JSON.stringify({token:t})});dBusy=false;
  if(r.error){renderDiscord();$('#dtokerr').textContent=r.error;return}dGuilds=null;dDraft=null;await loadDiscord()});
// The mapping saves as you change it: the channels that have an agent, and where DMs go. One still being set up
// (no channel or no agent yet) stays on the page until it's complete.
// Delegated approvals: on an Agents client's mapping, whether it may pass on your OK and for which kinds of work.
// Saved at once, from your browser only; the daemon checks every approval against its token and this mapping.
const dgPick={};
function delegRow(cid){const dg=aState&&aState.delegation;if(!dg||!String(cid).startsWith('agents:'))return'';
  const n=String(cid).slice(7),c=(dg.clients||{})[n];if(!c)return'';
  if(c.never)return `<div class="mdeleg small mut">Can't approve for you: ${esc(c.never)}.</div>`;
  const pick=c.on?c.scopes:(dgPick[n]||[]),days=c.on?Math.max(0,Math.ceil((c.expires*1000-Date.now())/86400000)):0;
  return `<div class="mdeleg"><label class="check"><input type="checkbox" data-dgon="${esc(n)}" ${c.on?'checked':''}> <span><b>Can approve for you</b>, from its own token only${c.on?`, ${days} day${days===1?'':'s'} left (ticking a kind renews it for ${dg.grant_days})`:''}${dg.switch?'':', <span class="mut">the switch above is off</span>'}${c.linked.length?` <span class="pill warn">linked with ${esc(c.linked.join(', '))}</span>`:''}${c.problem?` <span class="pill warn">${esc(c.problem)}</span>`:''}${c.recent?` <span class="mut">${c.recent} in the last day</span>`:''}</span></label>
    <div class="scopes">${dg.scopes.map(sc=>`<label class="check small"><input type="checkbox" data-dgscope="${esc(n)}" value="${esc(sc)}" ${pick.includes(sc)?'checked':''}> <span class="mono">${esc(sc)}</span></label>`).join('')}</div></div>`}
async function dgPut(path,body){const r=await api('/api/agentchannel/delegation'+path,{method:'PUT',headers:J,body:JSON.stringify(body)});
  if(r.error)tell(r.error);await loadAgents();renderDiscord()}
document.addEventListener('change',e=>{const t=e.target;
  if(t.dataset.dgswitch!==undefined)dgPut('',{switch:t.checked});
  const scopesOf=n=>[...document.querySelectorAll(`[data-dgscope="${CSS.escape(n)}"]`)].filter(x=>x.checked).map(x=>x.value);
  if(t.dataset.dgon){const n=t.dataset.dgon,sc=scopesOf(n);
    if(t.checked&&!sc.length){t.checked=false;tell('Tick the kinds of work it may approve first.');return}
    dgPut('/'+encodeURIComponent(n),{on:t.checked,scopes:sc})}
  if(t.dataset.dgscope){const n=t.dataset.dgscope,c=((aState.delegation||{}).clients||{})[n]||{},sc=scopesOf(n);dgPick[n]=sc;
    if(c.on)dgPut('/'+encodeURIComponent(n),{on:sc.length>0,scopes:sc})}});
async function saveMap(){const routes=dDraft.routes.filter(r=>r.channel_id&&(r.agents||[]).length);
  const r=await api('/api/discord',{method:'PUT',headers:J,body:JSON.stringify({routes,dm:dDraft.dm})});
  if(!r.error&&dState){dState.routes=JSON.parse(JSON.stringify(routes));dState.dm=dDraft.dm}
  renderDiscord();const s=$('#dsaved');if(s){s.className='small '+(r.error?'err':'ok');s.textContent=r.error||'Saved'}}
document.addEventListener('change',e=>{const t=e.target;if(!dDraft)return;
  if(t.dataset.droute!==undefined){dDraft.routes[+t.dataset.droute][t.dataset.dfield]=t.value;renderDiscord()}
  if(t.dataset.daddagent!==undefined&&t.value){const r=dDraft.routes[+t.dataset.daddagent];r.agents=r.agents||[];
    // The first agent added receives and sends; after that, one that only posts here is the likelier want.
    const [cwd,name]=t.value.split('\t');
    if(!r.agents.some(a=>a.cwd===cwd&&(a.name||'').toLowerCase()===name.toLowerCase()))r.agents.push({cwd,name,receives:!r.agents.some(a=>a.receives),sends:true});saveMap()}
  if(t.dataset.ddm!==undefined){dDraft.dm=t.value;saveMap()}
  if(t.dataset.dopt){const v=t.type==='checkbox'?t.checked:Number(t.value);api('/api/discord',{method:'PUT',headers:J,body:JSON.stringify({[t.dataset.dopt]:v})}).then(()=>loadDiscord())}
  if(t.dataset.dbots!==undefined)api('/api/discord',{method:'PUT',headers:J,body:JSON.stringify({trusted_bots:t.value})}).then(()=>loadDiscord());
  if(t.dataset.dusers!==undefined)api('/api/discord',{method:'PUT',headers:J,body:JSON.stringify({allowed_users:t.value})}).then(()=>loadDiscord());
  if(t.dataset.dact==='enabled')api('/api/discord',{method:'PUT',headers:J,body:JSON.stringify({enabled:t.checked})}).then(()=>loadDiscord())});
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t||!dDraft&&!t.dataset.dact)return;
  if(t.dataset.dremove!==undefined){const r=dDraft.routes[+t.dataset.dremove];
    if(r.channel_id&&(r.agents||[]).length&&!await ask(`Stop using ${chanName(r.channel_id)}? Its agents no longer hear or post there.`))return;
    dDraft.routes.splice(+t.dataset.dremove,1);saveMap()}
  if(t.dataset.dunagent){const [i,j]=t.dataset.dunagent.split(':').map(Number);dDraft.routes[i].agents.splice(j,1);saveMap()}
  if(t.dataset.dflag){const [i,j,f]=t.dataset.dflag.split(':');const a=dDraft.routes[+i].agents[+j];a[f]=!a[f];saveMap()}
  if(t.dataset.dtest){const r=await post('/api/discord/test',{channel_id:t.dataset.dtest});t.textContent=r.error?'Failed':'Sent ✓';if(r.error)tell(r.error)}
  const a=t.dataset.dact;if(!a)return;
  if(a==='addroute'){dDraft.routes.push({channel_id:'',agents:[]});renderDiscord()}
  if(a==='refresh'){const r=await api('/api/discord/channels?fresh=1');dGuilds=r.guilds||[];renderDiscord()}
  if(a==='forget'&&await ask('Disconnect the Discord bot? The channel mapping is kept.')){await api('/api/discord',{method:'DELETE'});dGuilds=null;await loadDiscord()}
  if(a==='reconnect'){await post('/api/discord/reconnect');setTimeout(()=>loadDiscord(),2000)}
  if(a==='check')await loadDiscord(true);
});
// A chat's platform from its id, and that platform's logo.
const SLACK_LOGO='<svg viewBox="0 0 24 24" aria-hidden="true"><path stroke="#fff" stroke-width="2.6" stroke-linecap="round" fill="none" d="M9 4.5v15M15 4.5v15M4.5 9h15M4.5 15h15"/></svg>';
const PLAT={discord:['Discord','#5865F2',DISCORD_LOGO],telegram:['Telegram','#26A5E4',TG_LOGO],slack:['Slack','#4A154B',SLACK_LOGO],teams:['Teams','#4B53BC','<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="#fff" d="M4 6.5h10v2.6h-3.6V18H7.6V9.1H4z"/><circle cx="18" cy="7.5" r="2" fill="#fff"/><path fill="#fff" d="M15.5 10.5h5v4.8a2.5 2.5 0 0 1-5 0z"/></svg>'],agents:['Agents','#0F766E','<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" d="M8 9l-4 3 4 3M16 9l4 3-4 3M13.5 6l-3 12"/></svg>']};
const platOf=id=>String(id).startsWith('tg:')?'telegram':String(id).startsWith('slack:')?'slack':String(id).startsWith('teams:')?'teams':String(id).startsWith('agents:')?'agents':'discord';
const platLogo=id=>{const [name,color,logo]=PLAT[platOf(id)];return `<span class="mlogo" title="${name}" style="background:${color}">${logo}</span>`};
const OTHER=g=>g.id==='telegram'||g.id==='slack'||g.id==='teams'||g.id==='agents';
// -- Telegram: the bot's token, who may talk to it, and the chats it has heard from ------------------
let tState=null,tBusy=false;
async function loadTelegram(){const before=JSON.stringify(Object.keys(tState?.chats||{}));tState=await api('/api/telegram');renderTelegram();
  // A chat the bot heard from for the first time joins the mapping's picker.
  if(before!==JSON.stringify(Object.keys(tState.chats||{}))&&dState){dGuilds=null;loadDiscord()}}
let tShown=null;
function renderTelegram(){const t=tState;if(!t)return;
  const label={online:'Online',connecting:'Connecting…',error:'Error',off:'Turned off',unconfigured:'Not set up'}[t.state]||t.state;
  $('#tgstatus').innerHTML=platState(t.configured,t.state,label,t.user&&'@'+t.user,t.error)+((t.strangers||[]).length?` <span class="pill warn">${t.strangers.length} waiting</span>`:'');
  // The mapping's test buttons follow the bot's state; redrawn only when it changes, not on every poll mid-edit.
  if(dState&&t.state!==tShown){tShown=t.state;renderDiscord()}
  panels({ptelegram:!t.configured||t.state==='error'||(t.strangers||[]).length>0});
  $('#tstep1').classList.toggle('done',t.configured);$('#tstep2').classList.toggle('done',t.configured&&(t.allowed_users||[]).length>0);
  $('#tstep1b').innerHTML=t.configured?`<p class="meta">Token <span class="mono">${esc(t.token_hint)}</span> saved. <label class="small"><input type="checkbox" data-tact="enabled" ${t.enabled?'checked':''}> Bot running</label> <button class="ghost small" data-tact="forget">Disconnect</button></p>`
   :`<p class="meta">In Telegram, message <a href="https://t.me/BotFather" target="_blank" rel="noreferrer">@BotFather ↗</a>, send <span class="mono">/newbot</span>, and pick a name and a username. It answers with a token: paste it here.</p>
     <form class="addline" id="ttoken"><input type="password" class="mono grow" autocomplete="off" spellcheck="false" placeholder="123456789:AAE…" name="token"><button type="submit" ${tBusy?'disabled':''}>${tBusy?'Checking…':'Connect'}</button></form><p class="small err" id="ttokerr"></p>`;
  const strangers=(t.strangers||[]).map(x=>`<div class="addline small"><b>${esc(x.name)}</b>${x.username?` @${esc(x.username)}`:''} <span class="mono mut">${esc(x.id)}</span> <span class="mut">in ${esc(x.chat_name||x.chat)}, ${ago(x.ts)} ago</span>
      <button class="small" data-tallow="${esc(x.id)}">Allow</button><button class="ghost small" data-tdismiss="${esc(x.id)}">Dismiss</button></div>`).join('');
  $('#tstep2b').innerHTML=!t.configured?'':`<p class="meta">Open <a href="https://t.me/${esc(t.user)}" target="_blank" rel="noreferrer">@${esc(t.user)} ↗</a> and send it any message. You show up here; allow yourself, and the bot answers you from then on.</p>
    ${strangers?`<p class="meta"><b>Wrote to the bot, not allowed yet:</b></p>${strangers}`:'<p class="small mut">Nobody waiting. This updates by itself.</p>'}
    <p class="meta" style="margin-top:8px">Allowed (Telegram user ids, separated by commas): they can message agents and answer buttons as you do.</p>
    <div class="addline"><input class="mono" placeholder="e.g. 123456789" value="${esc((t.allowed_users||[]).join(', '))}" data-tusers style="flex:1;min-width:0"></div>`;
  $('#tstep3b').innerHTML=!t.configured?'':`<p class="meta">Every chat the bot has heard from, your private chat with it or a group you added it to, is listed under <b>Channel ⇄ Agent Mappings</b>, below.
    ${t.reads_messages?'In groups it reads every message.':'In groups, Telegram shows the bot only commands, @mentions and replies to it. To talk without @mentioning, send <span class="mono">/setprivacy</span> to @BotFather, choose Disable, then remove the bot from the group and add it again.'}
    Commands work too: <span class="mono">/status</span>, <span class="mono">/inbox</span>, <span class="mono">/peerlink run loop 5m check the deploy</span>.</p>`}
document.addEventListener('submit',async e=>{if(e.target.id!=='ttoken')return;e.preventDefault();const tok=e.target.token.value.trim();if(!tok)return;
  tBusy=true;renderTelegram();const r=await api('/api/telegram',{method:'PUT',headers:J,body:JSON.stringify({token:tok})});tBusy=false;
  if(r.error){renderTelegram();$('#ttokerr').textContent=r.error;return}await loadTelegram()});
document.addEventListener('change',e=>{const t=e.target;
  if(t.dataset.tusers!==undefined)api('/api/telegram',{method:'PUT',headers:J,body:JSON.stringify({allowed_users:t.value})}).then(loadTelegram);
  if(t.dataset.tact==='enabled')api('/api/telegram',{method:'PUT',headers:J,body:JSON.stringify({enabled:t.checked})}).then(loadTelegram)});
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t)return;
  if(t.dataset.tallow){await api('/api/telegram',{method:'PUT',headers:J,body:JSON.stringify({allow:t.dataset.tallow})});loadTelegram()}
  if(t.dataset.tdismiss){await api('/api/telegram',{method:'PUT',headers:J,body:JSON.stringify({dismiss:t.dataset.tdismiss})});loadTelegram()}
  if(t.dataset.tact==='forget'&&await ask('Disconnect the Telegram bot? The chat mapping and allowed people are kept.')){await api('/api/telegram',{method:'DELETE'});loadTelegram()}});
// -- Slack: the app's two tokens, who may talk to it, and the conversations it is in --------------------
let sState=null,sBusy=false,sShown=null;
async function loadSlack(){const before=JSON.stringify(sState?.chats||{});sState=await api('/api/slack');renderSlack();
  if(before!==JSON.stringify(sState.chats||{})&&dState){dGuilds=null;loadDiscord()}}
function renderSlack(){const t=sState;if(!t)return;
  const label={online:'Online',connecting:'Connecting…',error:'Error',off:'Turned off',unconfigured:'Not set up'}[t.state]||t.state;
  $('#slstatus').innerHTML=platState(t.configured,t.state,label,t.user&&`${t.user}${t.team?' in '+t.team:''}`,t.error)+((t.strangers||[]).length?` <span class="pill warn">${t.strangers.length} waiting</span>`:'');
  if(dState&&t.state!==sShown){sShown=t.state;renderDiscord()}
  panels({pslack:t.configured&&(t.state==='error'||(t.strangers||[]).length>0)});
  $('#sstep1').classList.toggle('done',t.configured);$('#sstep2').classList.toggle('done',t.configured&&(t.allowed_users||[]).length>0);
  // The token form is left alone while it's being filled in: the page polls.
  if(t.configured||!$('#stoken')||sBusy!==($('#stoken').dataset.busy==='1'))$('#sstep1b').innerHTML=t.configured?`<p class="meta">Tokens <span class="mono">${esc(t.token_hint)}</span> and <span class="mono">${esc(t.app_token_hint)}</span> saved. <label class="small"><input type="checkbox" data-sact="enabled" ${t.enabled?'checked':''}> App running</label> <button class="ghost small" data-sact="forget">Disconnect</button></p>`
   :`<p class="meta"><a href="${esc(t.manifest_url)}" target="_blank" rel="noreferrer"><button type="button">Create the app on Slack ↗</button></a> The link fills in everything the app needs; pick your workspace and click <b>Create</b>.</p>
     <p class="meta"><b>App-level token:</b> on the app's <b>Basic Information</b> page, under <b>App-Level Tokens</b>, click <b>Generate Token and Scopes</b>, add the scope <span class="mono">connections:write</span>, and copy the token (it starts <span class="mono">xapp-</span>).</p>
     <p class="meta"><b>Bot token:</b> on <b>Install App</b>, click <b>Install to Workspace</b>, allow it, and copy the <b>Bot User OAuth Token</b> (it starts <span class="mono">xoxb-</span>).</p>
     <form class="addline" id="stoken" data-busy="${sBusy?1:0}"><input type="password" class="mono grow" autocomplete="off" spellcheck="false" placeholder="App-level token, xapp-…" name="app_token"><input type="password" class="mono grow" autocomplete="off" spellcheck="false" placeholder="Bot token, xoxb-…" name="token"><button type="submit" ${sBusy?'disabled':''}>${sBusy?'Checking…':'Connect'}</button></form><p class="small err" id="stokerr"></p>`;
  const strangers=(t.strangers||[]).map(x=>`<div class="addline small"><b>${esc(x.name)}</b> <span class="mono mut">${esc(x.id)}</span> <span class="mut">in ${esc(x.chat_name||x.chat)}, ${ago(x.ts)} ago</span>
      <button class="small" data-sallow="${esc(x.id)}">Allow</button><button class="ghost small" data-sdismiss="${esc(x.id)}">Dismiss</button></div>`).join('');
  if(document.activeElement?.dataset?.susers===undefined)$('#sstep2b').innerHTML=!t.configured?'':`<p class="meta">In Slack, find <b>${esc(t.user||'peerlink')}</b> under <b>Apps</b> and send it any message. You show up here; allow yourself, and it answers you from then on.</p>
    ${strangers?`<p class="meta"><b>Wrote to the app, not allowed yet:</b></p>${strangers}`:'<p class="small mut">Nobody waiting. This updates by itself.</p>'}
    <p class="meta" style="margin-top:8px">Allowed (Slack member ids, separated by commas): they can message agents and answer buttons as you do.</p>
    <div class="addline"><input class="mono" placeholder="e.g. U012AB3CD" value="${esc((t.allowed_users||[]).join(', '))}" data-susers style="flex:1;min-width:0"></div>`;
  $('#sstep3b').innerHTML=!t.configured?'':`<p class="meta">Your direct message with the app, and every channel it's in, is listed under <b>Channel ⇄ Agent Mappings</b>, below. To add it to a channel, type <span class="mono">/invite @${esc(t.user||'peerlink')}</span> there; it reads every message in that channel.
    Commands work too: <span class="mono">/peerlink status</span>, <span class="mono">/peerlink inbox</span>, <span class="mono">/peerlink run loop 5m check the deploy</span>.</p>`}
document.addEventListener('submit',async e=>{if(e.target.id!=='stoken')return;e.preventDefault();const tok=e.target.token.value.trim(),app=e.target.app_token.value.trim();if(!tok||!app){$('#stokerr').textContent='Paste both tokens.';return}
  sBusy=true;const r=await api('/api/slack',{method:'PUT',headers:J,body:JSON.stringify({token:tok,app_token:app})});sBusy=false;
  if(r.error){$('#stokerr').textContent=r.error;return}await loadSlack()});
document.addEventListener('change',e=>{const t=e.target;
  if(t.dataset.susers!==undefined)api('/api/slack',{method:'PUT',headers:J,body:JSON.stringify({allowed_users:t.value})}).then(()=>{t.blur();loadSlack()});
  if(t.dataset.sact==='enabled')api('/api/slack',{method:'PUT',headers:J,body:JSON.stringify({enabled:t.checked})}).then(loadSlack)});
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t)return;
  if(t.dataset.sallow){await api('/api/slack',{method:'PUT',headers:J,body:JSON.stringify({allow:t.dataset.sallow})});loadSlack()}
  if(t.dataset.sdismiss){await api('/api/slack',{method:'PUT',headers:J,body:JSON.stringify({dismiss:t.dataset.sdismiss})});loadSlack()}
  if(t.dataset.sact==='forget'&&await ask('Disconnect the Slack app? The channel mapping and allowed people are kept.')){await api('/api/slack',{method:'DELETE'});loadSlack()}});
// Someone messaging the bot, or a chat it joins, shows up without a reload.
setInterval(()=>{if(location.hash==='#channels'&&tState?.configured&&!document.hidden)loadTelegram()},4000);
setInterval(()=>{if(location.hash==='#channels'&&!document.hidden&&(sState?.configured||!sState))loadSlack()},4000);
// -- Teams: signed in as you with a device code; your chats are mapped like any channel ----------------------------
let mState=null,mBusy=false,mShown=null,mOwn=false;
async function loadTeams(){const before=JSON.stringify(mState?.chats||{});mState=await api('/api/teams');renderTeams();
  if(before!==JSON.stringify(mState.chats||{})&&dState){dGuilds=null;loadDiscord()}}
function renderTeams(){const t=mState;if(!t)return;
  const label={online:'Online',connecting:'Connecting…',error:'Error',off:'Turned off',unconfigured:'Not set up'}[t.state]||t.state;
  $('#tmstatus').innerHTML=platState(t.configured,t.state,label,t.user,t.error)+((t.strangers||[]).length?` <span class="pill warn">${t.strangers.length} waiting</span>`:'');
  if(dState&&t.state!==mShown){mShown=t.state;renderDiscord()}
  panels({pteams:(t.configured&&t.state==='error')||!!t.sign_in});
  $('#mstep1').classList.toggle('done',t.configured&&t.state!=='error');
  const s=t.sign_in;
  // The app-id fields are left alone while they're being filled in: the page polls.
  if(document.activeElement?.closest?.('#mstep1b')&&!s)return;
  $('#mstep1b').innerHTML=s?(s.error?`<p class="small err">${esc(s.error)}</p><p><button data-mact="cancel">Start again</button></p>`
     :s.browser?`<p class="meta">Finish signing in on Microsoft's page, in the tab that opened. Microsoft sends you back to peerlink when you're done.</p>
       <p class="small mut">Waiting for you to sign in. This updates by itself. <a href="${esc(s.auth_url)}" target="_blank" rel="noreferrer">Open the page again ↗</a> <button class="ghost small" data-mact="cancel">Cancel</button></p>`
     :`<p class="meta">Open <a href="${esc(s.verification_uri)}" target="_blank" rel="noreferrer">${esc(s.verification_uri)} ↗</a> and enter this code, then sign in with your work account:</p>
       <p><span class="mono" style="font-size:1.6em;letter-spacing:.12em">${esc(s.user_code)}</span> <button class="ghost small" data-mcopy="${esc(s.user_code)}">Copy</button></p>
       <p class="small mut">Waiting for you to sign in. This updates by itself. <button class="ghost small" data-mact="cancel">Cancel</button></p>`)
   :t.configured&&t.state!=='error'?`<p class="meta">Signed in${t.user?` as <b>${esc(t.user)}</b>`:''}${t.client_id?` through your app <span class="mono">${esc(t.client_id)}</span>`:''}. <label class="small"><input type="checkbox" data-mact="enabled" ${t.enabled?'checked':''}> Reading chats</label> <button class="ghost small" data-mact="forget">Sign out</button></p>`
   :`<p class="meta">${t.configured?'Teams signed you out; sign in again. ':''}You get a code to enter at microsoft.com/devicelogin. There's nothing to register: the sign-in goes through Microsoft's own <b>Graph Command Line Tools</b> app, which is what your company's sign-in log will show, asking to read and send your chat messages. If your company blocks signing in with a code ("You don't have access to this"), use <b>Sign in in this browser</b> on the computer peerlink runs on.</p>
     <p><button data-mact="sign-in" ${mBusy?'disabled':''}>${mBusy?'Asking Microsoft…':'Sign in with Microsoft'}</button> <button class="ghost" data-mact="sign-in-browser" ${mBusy?'disabled':''} title="For a company that blocks signing in with a code. Use a browser on the computer peerlink runs on.">Sign in in this browser</button> <button class="ghost small" data-mact="own">${mOwn?'Use Microsoft\'s app':'Use your own app instead'}</button></p>
     ${mOwn?`<p class="meta">An app registered in Entra, for when your company blocks Microsoft's or won't let you approve chat access: a public client (<b>Allow public client flows</b> on) with the delegated permissions <span class="mono">User.Read</span> and <span class="mono">Chat.ReadWrite</span>, and <span class="mono">http://localhost</span> as a Mobile and desktop redirect URI for signing in in this browser.</p>
       <div class="addline"><input class="mono grow" id="mclient" placeholder="Application (client) id" value="${esc(t.client_id||'')}" spellcheck="false"><input class="mono" id="mtenant" placeholder="Tenant id or domain (optional)" value="${esc(t.tenant||'')}" spellcheck="false"></div>`:''}
     <p class="small err" id="mterr"></p>`;
  const strangers=(t.strangers||[]).map(x=>`<div class="addline small"><b>${esc(x.name)}</b> <span class="mono mut">${esc(x.id)}</span> <span class="mut">in ${esc(x.chat_name||x.chat)}, ${ago(x.ts)} ago</span>
      <button class="small" data-mallow="${esc(x.id)}">Allow</button><button class="ghost small" data-mdismiss="${esc(x.id)}">Dismiss</button></div>`).join('');
  if(document.activeElement?.dataset?.musers===undefined)$('#mstep2b').innerHTML=!t.configured?'':`<p class="meta">Your chats are listed under <b>Channel ⇄ Agent Mappings</b>, below${Object.keys(t.chats||{}).some(k=>k==='teams:48:notes')?', with <b>Chat with yourself</b> first among them for talking to agents alone':''}. Only chats you map are read: write in one and its agent gets it. Questions come as a numbered list; answer with the number.
    Commands work as words: <span class="mono">peerlink status</span>, <span class="mono">peerlink inbox</span>, <span class="mono">peerlink run loop 5m check the deploy</span>.</p>
    ${strangers?`<p class="meta"><b>Wrote in a mapped group chat, not allowed yet:</b></p>${strangers}`:''}
    <p class="meta" style="margin-top:8px">Besides you, allowed in group chats (Entra user ids, separated by commas):</p>
    <div class="addline"><input class="mono" placeholder="e.g. 0f1e2d3c-…" value="${esc((t.allowed_users||[]).join(', '))}" data-musers style="flex:1;min-width:0"></div>`}
document.addEventListener('change',e=>{const t=e.target;
  if(t.dataset.musers!==undefined)api('/api/teams',{method:'PUT',headers:J,body:JSON.stringify({allowed_users:t.value})}).then(()=>{t.blur();loadTeams()});
  if(t.dataset.mact==='enabled')api('/api/teams',{method:'PUT',headers:J,body:JSON.stringify({enabled:t.checked})}).then(loadTeams)});
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t)return;
  if(t.dataset.mcopy){navigator.clipboard?.writeText(t.dataset.mcopy);t.textContent='Copied'}
  if(t.dataset.mact==='own'){mOwn=!mOwn;renderTeams()}
  if(t.dataset.mact==='sign-in'||t.dataset.mact==='sign-in-browser'){const client_id=mOwn?($('#mclient')?.value||'').trim():'',tenant=mOwn?($('#mtenant')?.value||'').trim():'';
    // The tab opens now, while the click still counts, or the browser blocks it as a pop-up.
    const browser=t.dataset.mact==='sign-in-browser',tab=browser?window.open('about:blank','_blank'):null;
    mBusy=true;renderTeams();const r=await api('/api/teams/sign-in',{method:'POST',headers:J,body:JSON.stringify({client_id,tenant,browser})});mBusy=false;
    if(r.error){tab?.close();renderTeams();$('#mterr').textContent=r.error;return}
    if(tab)tab.location=r.auth_url;await loadTeams()}
  if(t.dataset.mact==='cancel'){await api('/api/teams/sign-in',{method:'DELETE'});loadTeams()}
  if(t.dataset.mallow){await api('/api/teams',{method:'PUT',headers:J,body:JSON.stringify({allow:t.dataset.mallow})});loadTeams()}
  if(t.dataset.mdismiss){await api('/api/teams',{method:'PUT',headers:J,body:JSON.stringify({dismiss:t.dataset.mdismiss})});loadTeams()}
  if(t.dataset.mact==='forget'&&await ask('Sign Teams out? The chat mapping and allowed people are kept.')){await api('/api/teams',{method:'DELETE'});loadTeams()}});
setInterval(()=>{if(location.hash==='#channels'&&!document.hidden&&(mState?.configured||mState?.sign_in||!mState))loadTeams()},3000);
// -- Agents: outside agents over MCP. Clients are added with the CLI (the token never passes through here); where they
// land, the switch and the port are set here, and a client can be switched off or revoked here.
let aState=null,aShown=null;
async function loadAgents(){const before=JSON.stringify((aState?.clients||[]).map(c=>c.name));aState=await api('/api/agentchannel');renderAgents();
  if(before!==JSON.stringify((aState.clients||[]).map(c=>c.name))&&dState){dGuilds=null;loadDiscord()}}
function renderAgents(){const a=aState;if(!a||a.error===undefined&&!a.state)return;
  const label={online:'Online',off:'Turned off',error:'Error',unconfigured:'No clients'}[a.state]||a.state;
  $('#agstatus').innerHTML=platState(a.clients.length>0||a.registration,a.state,label,a.state==='online'&&`127.0.0.1:${a.port}`,a.error)+((a.pending||[]).length?` <span class="pill warn">${a.pending.length} waiting</span>`:'');
  panels({pagents:(a.pending||[]).length>0});
  if(dState&&a.state!==aShown){aShown=a.state;renderDiscord()}
  if(document.activeElement&&$('#agbody').contains(document.activeElement))return;
  const rows=a.clients.map(c=>`<div class="addline small"><b class="mono">${esc(c.name)}</b>
      <label class="small"><input type="checkbox" data-agon="${esc(c.name)}" ${c.enabled?'checked':''}> On</label>
      <label class="small">Posts per minute <input type="number" min="1" max="120" value="${c.rate_per_min}" data-agrate="${esc(c.name)}" style="width:64px"></label>
      <label class="small" title="Clients it messages straight, with post_to_client, and that message it. Nobody here reads those.">Linked with <input type="text" value="${esc((c.links||[]).join(', '))}" data-aglinks="${esc(c.name)}" placeholder="none" style="width:120px"></label>
      <span class="mut">added ${esc((c.added||'').slice(0,10))}</span>${c.mapped?'':' <span class="pill warn">no agent receives it</span>'}
      <button class="ghost small" data-agrevoke="${esc(c.name)}">Revoke</button></div>`).join('');
  $('#agbody').innerHTML=`<h2>Where new clients land</h2>
    <p class="meta">A new client is mapped to this agent, which receives its posts. Change one client's agents under <b>Channel ⇄ Agent Mappings</b>, below.</p>
    <div class="addline">${agentSelect(a.default_to,'data-agto style="flex:1;min-width:0"','Pick an agent…')}</div>
    <h2>Asking to connect</h2>
    <label class="check"><input type="checkbox" data-agact="registration" ${a.registration?'checked':''}> Accept registrations</label>
    <p class="meta">A client sends its name and its token's hash to <span class="mono">/register</span> and gets a pairing code. Approve only a request whose code its owner told you themselves.</p>
    ${(a.pending||[]).map(p=>`<div class="addline small"><b class="mono">${esc(p.name)}</b> <span class="mono">${esc(p.code)}</span>
      <span class="mut">from ${esc(p.ip)}, ${ago(p.ts)} ago</span>
      <button class="small" data-agapprove="${esc(p.code)}">Approve</button><button class="ghost small" data-agdismiss="${esc(p.code)}">Dismiss</button></div>`).join('')
      ||`<p class="small mut">${a.registration?'Nobody waiting. This updates by itself.':'Registrations are off.'}</p>`}
    <h2>Clients</h2>${rows||'<p class="small mut">None yet.</p>'}
    <p class="meta" style="margin-top:8px">Or add one in a shell. The token stays in its file, made there if it doesn't exist (mode 600), and only its hash reaches peerlink:<br>
    <span class="mono">peerlink agents add &lt;name&gt; --token-file &lt;file&gt;</span>. Revoke with <span class="mono">peerlink agents revoke &lt;name&gt;</span> or the button above.</p>
    <h2>Endpoint</h2>
    <p class="meta">MCP (Streamable HTTP) at <span class="mono">http://127.0.0.1:${a.port}/mcp</span>, health at <span class="mono">/healthz</span>, listening on this machine only: put a tunnel with its own access control in front of it. Every call is logged to <span class="mono">~/.peerlink/agents/audit.jsonl</span>.</p>
    <label class="check"><input type="checkbox" data-agact="enabled" ${a.enabled?'checked':''}> Channel on</label>`}
const agPut=(path,body)=>api('/api/agentchannel'+path,{method:'PUT',headers:J,body:JSON.stringify(body)});
document.addEventListener('change',e=>{const t=e.target;
  if(t.dataset.agto!==undefined)agPut('',{default_to:t.value}).then(()=>{t.blur();loadAgents()});
  if(t.dataset.agact==='enabled')agPut('',{enabled:t.checked}).then(loadAgents);
  if(t.dataset.agact==='registration')agPut('',{registration:t.checked}).then(loadAgents);
  if(t.dataset.agon)agPut('/clients/'+encodeURIComponent(t.dataset.agon),{enabled:t.checked}).then(loadAgents);
  if(t.dataset.aglinks)agPut('/clients/'+encodeURIComponent(t.dataset.aglinks),{links:t.value.split(',').map(x=>x.trim()).filter(Boolean)}).then(r=>{if(r.error)tell(r.error);t.blur();loadAgents()});
  if(t.dataset.agrate)agPut('/clients/'+encodeURIComponent(t.dataset.agrate),{rate_per_min:+t.value}).then(()=>{t.blur();loadAgents()})});
document.addEventListener('click',async e=>{const t=e.target.closest('button');if(!t)return;
  if(t.dataset.agapprove&&await ask(`Approve the request with code ${t.dataset.agapprove}? Only if its owner told you that code themselves.`,{ok:'Approve'})){
    const r=await agPut('',{approve:t.dataset.agapprove});if(r.error)tell(r.error);loadAgents()}
  if(t.dataset.agdismiss){await agPut('',{dismiss:t.dataset.agdismiss});loadAgents()}
  if(t.dataset.agrevoke&&await ask(`Revoke ${t.dataset.agrevoke}? Its token stops working at once, and its chat's mapping is removed.`,{ok:'Revoke'})){
    await api('/api/agentchannel/clients/'+encodeURIComponent(t.dataset.agrevoke),{method:'DELETE'});loadAgents()}});
setInterval(()=>{if(location.hash==='#channels'&&!document.hidden)loadAgents()},5000);
// Invited in another tab, or back from the Developer Portal: look again when this tab gets focus.
window.addEventListener('focus',()=>{if(location.hash==='#channels'&&dState?.configured){dGuilds=null;loadDiscord(true)}});
window.addEventListener('hashchange',()=>{if(location.hash==='#discord')location.hash='#channels';if(location.hash==='#channels'){loadDiscord();loadTelegram();loadSlack();loadTeams();loadAgents()}});

// Standing rules, on their own page: yours to add, change, turn off or delete; an agent's proposal to approve.
let allRules=[];
async function loadRules(){const r=await api('/api/rules');if(!r||r.error)return;allRules=r.rules||[];
  // The nav counts proposals waiting for you, highlighted, else the rules in force.
  const waiting=allRules.filter(x=>x.status==='pending').length,cnt=$('#n-rules');
  cnt.textContent=waiting||allRules.filter(x=>x.status==='active').length||'';cnt.classList.toggle('hot',!!waiting);
  const spaces=[...new Set([...livePeers.map(x=>x.space).filter(Boolean),...allRules.map(x=>x.space).filter(x=>x!=='*')])].sort();
  const sopts=sel=>`<option value="*" ${sel==='*'?'selected':''}>Every space</option>`+spaces.map(n=>`<option value="${esc(n)}" ${sel===n?'selected':''}>${esc(n)}</option>`).join('');
  const sel=$('#rulespace');if(sel&&document.activeElement!==sel){const was=sel.value||'*';sel.innerHTML=sopts(was)}
  if(document.activeElement&&document.activeElement.closest('#rulelist'))return;
  const row=x=>x.status==='pending'?`<div class="rule" data-rule="${esc(x.id)}"><span class="pill warn">needs approval</span><span class="grow"><b>${esc(x.by)}</b> proposes for <b>${esc(x.space==='*'?'every space':x.space)}</b>: ${esc(x.text)}</span><button data-ruleok="approve">Approve</button><button class="ghost" data-ruleok="deny">Deny</button></div>`
    :`<div class="rule${x.status==='off'?' off':''}" data-rule="${esc(x.id)}"><select data-rulespace aria-label="Space">${sopts(x.space)}</select><input type="text" data-ruletext value="${esc(x.text)}" maxlength="600" aria-label="Rule ${esc(x.id)}"><span class="small mut">${esc(x.id)}${x.by?', '+esc(x.by):''}</span><button class="ghost small" data-ruleset="${x.status==='off'?'active':'off'}">${x.status==='off'?'Turn on':'Turn off'}</button><button class="ghost small danger" data-ruledel>Delete</button></div>`;
  const shown=allRules.filter(x=>['pending','active','off'].includes(x.status)).sort((a,b)=>(a.status==='pending'?0:1)-(b.status==='pending'?0:1)||a.created-b.created);
  $('#rulelist').innerHTML=shown.map(row).join('')||'<div class="empty">No rules yet.</div>'}
const ruleOf=e=>e.target.closest('[data-rule]')?.dataset.rule;
document.addEventListener('submit',async e=>{if(e.target.id!=='ruleform')return;e.preventDefault();const f=e.target;
  const r=await post('/api/rules',{space:f.elements.space.value,text:f.elements.text.value});$('#rulemsg').textContent=r.error||'';if(!r.error)f.elements.text.value='';loadRules()});
document.addEventListener('click',async e=>{const id=ruleOf(e);if(!id)return;const b=e.target.closest('button');if(!b)return;let r;
  if(b.dataset.ruleok)r=await post('/api/inbox',{kind:'approval',id,action:b.dataset.ruleok});
  else if(b.dataset.ruleset)r=await post('/api/rules/'+encodeURIComponent(id),{status:b.dataset.ruleset});
  else if(b.dataset.ruledel!==undefined){if(!await ask('Delete this rule? Agents stop getting it from their next prompt.'))return;r=await post('/api/rules/'+encodeURIComponent(id),{delete:true})}
  if(r&&r.error)tell(r.error);b.blur();loadRules();refresh(true)});
document.addEventListener('change',async e=>{const id=ruleOf(e);if(!id)return;const t=e.target;
  const r=t.dataset.ruletext!==undefined?await post('/api/rules/'+encodeURIComponent(id),{text:t.value}):t.dataset.rulespace!==undefined?await post('/api/rules/'+encodeURIComponent(id),{space:t.value}):null;
  if(r&&r.error)tell(r.error);t.blur();loadRules()});
window.addEventListener('hashchange',()=>{if(location.hash==='#rules')loadRules()});
// On the Rules page every 5s; elsewhere every minute, for the count in the nav.
let rulesAt=0;loadRules().catch(()=>{});
setInterval(()=>{if(document.hidden)return;const n=Date.now();if(location.hash==='#rules'||n-rulesAt>60000){rulesAt=n;loadRules().catch(()=>{})}},5000);
async function loadCfg(){cfg=await api('/api/config');if(cfg.error&&cfg.max_hops===undefined)throw new Error('!'+cfg.error);const f=$('#cfg');
  panels({swake:true,sctx:true,sapprove:true,ssee:false,sguide:false,slimits:false,sremote:!!(cfg.remotes||[]).length});
  const vin=$('#vin');if(vin&&cfg.voice_input&&![...vin.options].some(o=>o.value===cfg.voice_input))vin.add(new Option(cfg.voice_input,cfg.voice_input));
  for(const el of f.elements){if(!el.name)continue;const v=cfg[el.name];
    if(el.type==='checkbox')el.checked=!!v;else if(el.name==='remotes')el.value=(v||[]).join('\n');else if(el.name==='socket_delivery_agents')el.value=(v||[]).join(', ');else el.value=v??''}
  $('#guidance').placeholder=cfg.default_guidance||'';
  loadVoice();loadHerdrMods();
}
// Voice: the helper's state under its switches, polled while it installs or fetches a speech model.
let voiceTimer=0;
function showModels(v){const box=$('#vmodel');if(!box||!v.models)return;
  if(document.activeElement!==box){box.innerHTML=v.models.map(m=>`<option value="${esc(m.name)}">${esc(m.name)} (${m.mb>=1000?(m.mb/1000).toFixed(1)+' GB':m.mb+' MB'}, ${esc(m.about)})${m.hint?' *':''}</option>`).join('');
    box.value=v.fetch?v.fetch.model:v.model}
  const m=v.models.find(x=>x.name===box.value)||{};
  $('#vmodelhint').textContent=v.fetch?'Fetching '+v.fetch.model+': '+Math.floor(100*v.fetch.done/(v.fetch.total||1))+'%. Voice keeps using '+v.model+' until it is checked.'
    :(m.hint?'* '+m.hint+'. ':'')+(v.installed&&m.name&&!m.here?'Choosing it fetches it first.':'')}
// herdr mods: what's installed, what the herdr app loaded (its Spaces list records it), what the mods folder has.
const modsVer=x=>x&&x.version?x.version+(x.commit?' ('+x.commit.slice(0,7)+')':''):'';
async function loadHerdrMods(){let v;try{v=await api('/api/herdr/mods')}catch(e){return}if(!v||v.error)return;
  const e=$('#hmver'),parts=[],i=v.installed,l=v.loaded,s=v.source,when=t=>{const d=new Date(t);return isNaN(d)?'':' on '+d.toLocaleString([],{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})};
  parts.push('Installed: '+(i?esc(modsVer(i))+when(i.installed_at):v.app?'not known yet (install once to record it)':"none (the herdr app isn't set up here)"));
  parts.push('Loaded in herdr: '+(l?esc(modsVer(l)):'not known (the Spaces list records it when herdr starts)'));
  if(v.restart)parts.push(`<b style="color:var(--warn)">Restart herdr to load ${esc(modsVer(i))}</b>`);
  if(s)parts.push('Mods folder: '+(s.version?esc(modsVer(s)):'no VERSION file')+(v.newer?' (not installed yet)':'')+(s.behind?` · origin/${esc(s.clone.branch)} has newer commits (as last fetched)`:''));
  e.innerHTML=parts.join(' · ')}
async function loadVoice(){let v;try{v=await api('/api/voice')}catch(e){return}if(!v||v.error)return;
  showModels(v);
  const busy=v.helper==='installing';
  $('#vmsg').textContent=busy?'Installing: '+(v.install||'starting')+'…':v.error?'Voice helper: '+v.error
    :!v.installed?$('#vmsg').textContent:!v.on?'The voice helper is installed. Switch Voice on and save to start listening.'
    :v.paused?'Installed. Paused from the mic chip in the herdr app.':v.helper==='running'?'Listening.':'Installed; the helper is '+v.helper+'.';
  if(v.warning&&!busy)$('#vmsg').textContent='Voice: '+v.warning;
  else if(v.helper==='running'&&v.device&&!v.paused&&v.on)$('#vmsg').textContent='Listening on '+v.device+'.';
  if(v.whisper_cli&&v.helper==='running'&&!busy)$('#vmsg').textContent+=' Transcribing with '+v.whisper_cli+' (the speech-to-text package didn\'t load).';
  if(v.backend&&v.helper==='running'&&!busy)$('#vmsg').textContent+=' Whisper runs on '+(v.backend==='CUDA'?'the GPU (CUDA)':v.backend==='Metal'?'the GPU (Metal)':'the CPU')+(v.backend_why?': '+v.backend_why:'')+'.';
  else if(v.gpu_build==='missing'&&v.installed&&!busy)$('#vmsg').textContent+=' Install the voice helper again to fetch whisper.cpp\'s CUDA build and use the GPU.';
  document.querySelector('[data-act=voiceinstall]').textContent=v.installed?'Install the voice helper again':'Install the voice helper';
  if(v.installed)loadInputs();
  clearTimeout(voiceTimer);if(busy||v.fetch||v.helper==='starting')voiceTimer=setTimeout(loadVoice,1500)}
$('#vmodel').addEventListener('change',async e=>{const name=e.target.value;$('#vmodelhint').textContent='Switching to '+name+'…';
  const r=await post('/api/voice/model',{model:name});if(r.error){$('#vmodelhint').textContent=r.error;return}e.target.blur();loadVoice()});
// The microphones to choose from: "System default" (follows macOS's choice), then each input the helper sees.
async function loadInputs(){let r;try{r=await api('/api/voice/devices')}catch(e){return}if(!r||r.error)return;
  const box=$('#vin');if(!box||document.activeElement===box)return;const cur=cfg&&cfg.voice_input||'';
  const names=(r.devices||[]).slice();if(cur&&!names.includes(cur))names.push(cur);
  box.innerHTML='<option value="">System default'+(r.default?' ('+esc(r.default)+')':'')+'</option>'
    +names.map(n=>`<option value="${esc(n)}">${esc(n)}${(r.devices||[]).includes(n)?'':' (not connected)'}</option>`).join('');
  box.value=cur}
$('#cfg').addEventListener('submit',async e=>{e.preventDefault();const f=e.target,b={};
  for(const el of f.elements){if(!el.name)continue;
    b[el.name]=el.type==='checkbox'?el.checked:el.type==='number'?Number(el.value):el.name==='remotes'?el.value.split('\n').map(s=>s.trim()).filter(Boolean)
      :el.name==='socket_delivery_agents'?el.value.split(',').map(s=>s.trim()).filter(Boolean):el.value}
  // Socket delivery with no list switches every agent at once: say so before it goes on.
  if(b.socket_delivery&&!cfg.socket_delivery&&!b.socket_delivery_agents.length
     &&!await ask('Switch every agent to delivery straight into its session? The agent list is empty, so this applies to all of them. To try it on one agent, put its name in the list first.',{ok:'Switch all'})){
    f.elements.socket_delivery.checked=false;$('#saved').textContent='Not saved: socket delivery stays off';return}
  const r=await api('/api/config',{method:'PUT',headers:J,body:JSON.stringify(b)});
  if(r&&r.error){$('#saved').textContent='Not saved: '+r.error;return}
  cfg=r;$('#saved').textContent=r.start_at_login_error?'Saved, but starting at login could not be set up: '+r.start_at_login_error:'Saved '+new Date().toLocaleTimeString()});
// Poll every 2 s; while the daemon is unreachable say so, back off to 10 s, and pick up again once it's back.
let misses=0;
// The daemon answered, but with an error: say what it said, since "can't reach" would send you looking in the wrong place.
function offline(e){const m=String(e?.message||'');
  $('#offwhy').textContent=m.startsWith('!')?`The peerlink daemon is running but couldn't build this page: ${m.slice(1)}. The reason is also in daemon.log, in peerlink's folder.`
    :e instanceof TypeError&&!/fetch|network|load/i.test(m)?`This page hit an error drawing itself: ${m}. Reload it; if it stays, report it.`
    :"Can't reach the peerlink daemon. This page reconnects once it's back.";
  $('#offline').style.display='block'}
function connect(){if(!window.EventSource||signedOut)return;live?.close();live=new EventSource('/api/stream');
  live.onopen=()=>{streamOk=true};
  live.onmessage=e=>{const d=JSON.parse(e.data);lastSnap=d;
    if(misses){misses=0;$('#offline').style.display='none';loadCfg().catch(()=>{})}
    refresh(false,d).catch(()=>{})};
  // The browser retries the stream by itself; until it's back, tick() polls.
  live.onerror=()=>{streamOk=false}}
// With the stream up, tick only redraws now and then, so "idle 12m" stays true; without it, it polls.
async function tick(){
  try{if(streamOk&&lastSnap)await refresh(true,lastSnap);else{await refresh();if(misses){misses=0;$('#offline').style.display='none';await loadCfg();await refresh(true)}}}
  catch(e){if(!signedOut){misses++;offline(e)}}
  if(signedOut){live?.close();return}
  setTimeout(tick,streamOk?30000:misses?10000:2000)}
show();loadCfg().then(()=>refresh(true)).then(()=>{if(location.hash==='#discord')location.hash='#channels';else if(location.hash==='#channels'){loadDiscord();loadTelegram();loadSlack();loadTeams();loadAgents()}}).catch(e=>{misses=1;offline(e)}).finally(()=>{connect();setTimeout(tick,2000)});
</script></body></html>
"""
