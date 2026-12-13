---
name: RunLedger
description: A warm-violet operations ledger for inventory jobs and reports.
colors:
  action: "#5536bd"
  action-hover: "#4324a5"
  selected: "#f0ebff"
  focus: "#7955dc"
  canvas: "#f7f7fb"
  paper: "#fff"
  text: "#211b37"
  muted: "#635d74"
  line: "#e8e5ef"
  composition: "#211637"
  composition-text: "#fbf8ff"
  queued: "#ccab5b"
  running: "#9f84f0"
  completed: "#69c3a8"
  failed: "#ed929e"
typography:
  display:
    fontFamily: "Segoe UI, system-ui, sans-serif"
    fontSize: "clamp(34px, 3.65vw, 51px)"
    fontWeight: 730
    lineHeight: 1.05
    letterSpacing: "-.04em"
  title:
    fontSize: "18px"
    fontWeight: 710
    lineHeight: 1.25
    letterSpacing: "-.02em"
  button:
    fontSize: "13px"
    fontWeight: 670
    lineHeight: 1.2
  job-id:
    fontFamily: "ui-monospace, monospace"
    fontSize: "11px"
    lineHeight: 1.45
rounded:
  badge: "6px"
  field: "7px"
  control: "8px"
  panel: "12px"
spacing:
  control-gap: "8px"
  panel-gap: "18px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.paper}"
    typography: "{typography.button}"
    rounded: "{rounded.control}"
    padding: "0 13px"
  button-primary-hover:
    backgroundColor: "{colors.action-hover}"
  button-secondary:
    backgroundColor: "{colors.paper}"
    textColor: "#44395b"
    typography: "{typography.button}"
    rounded: "{rounded.control}"
    padding: "0 13px"
  field:
    backgroundColor: "#fcfbfe"
    textColor: "{colors.text}"
    rounded: "{rounded.field}"
    padding: "7px 9px"
  nav-active:
    backgroundColor: "{colors.selected}"
    textColor: "#4a309b"
    rounded: "{rounded.control}"
    padding: "11px 12px"
  badge-queued:
    backgroundColor: "#fcf2db"
    textColor: "#79531a"
    rounded: "{rounded.badge}"
    padding: "4px 6px"
  composition-panel:
    backgroundColor: "{colors.composition}"
    textColor: "{colors.composition-text}"
    rounded: "{rounded.panel}"
    padding: "20px 18px 16px"
---

# RunLedger Design System

## Overview

RunLedger is a light operations ledger with a warm-violet palette. The quiet workspace makes job state and the primary action easy to find. The dark queue composition panel gives the overall state mix a distinct place beside the individual jobs.

## Colors

Use violet for primary actions, selected controls, and keyboard focus. Set white surfaces on the pale canvas with soft violet-gray rules and dark plum text. Use amber for queued, lilac for running, mint for completed, and rose for failed. Match those hues across metric icons, state badges, and the composition legend, with darker text on light badges and brighter marks on the dark panel.

## Typography

Use Segoe UI with system fallbacks. Give the page title a strong weight and tight tracking, then step down to compact panel headings and muted supporting text. Use monospace for job IDs and SKUs, and tabular numerals for counts, attempts, and dates in the ledger.

## Layout

Use a sticky desktop rail, a slim workspace header, and a content column capped at 1590px. The overview puts four metrics in a divided strip above the ledger and composition panel. At 960px the panel moves below the ledger. At 720px navigation moves above the workspace and the metrics form a two-by-two grid. At 530px search spans the ledger header and the submitted timestamp moves out of the table. Job details retain the full timestamp.

## Elevation & Depth

Use tonal surfaces and thin rules for resting panels. The drawer and toast use soft shadows, and the drawer dims the workspace with a plum backdrop.

## Shapes

Use softly rounded panels, compact rounded controls and badges, and circular state dots. The composition ring and its dotted guide echo the circular state markers.

## Components

- **Controls.** Use solid violet for the primary action, outlined white for secondary actions, and a pale violet fill for selected filters and navigation. Keep a visible violet keyboard focus ring.
- **Ledger.** Keep fixed columns, a reserved table region, and a steady footer through loading and empty states. Background refresh keeps existing rows in place until new data arrives and restores focus to the matching row control when possible.
- **Queue composition.** Pair the ring with a center total and a text legend. Derive the ring and all counts from the same live summary, with an unfilled track when the queue is empty.
- **Drawers.** Use a right-edge panel with a scrolling body for submission and job details. Pointer activation uses a short 220ms fade and slide. Keyboard activation opens immediately, and reduced-motion preferences disable animations and transitions.
