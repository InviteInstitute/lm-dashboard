---
description: Track coding runs, inspect alerts and record interview notes for a VEXcode VR class or an authorized ZANY study.
---

# Learner Modeling Dashboard

Use the Dashboard to see who is rerunning code, trying changes or taking a break.
Select a student to inspect their program and runs before deciding whether to offer help.

![Eight test students on the board with five alerts in Needs Intervention](images/board.png)

## How it works

Each browser has its own board, roster, notes and interview picks.
Boards that track the same student share one copy of the program events.

```mermaid
flowchart TB
    accTitle: From program logs to the board
    accDescr: The Dashboard reads Reflecks and ZANY program events, analyzes them in a background process and serves the results through its API.
    vex[("Reflecks")] --> worker["Copy and analyze"]
    zany[("ZANY study")] --> worker
    worker --> db[("Dashboard database")]
    db --> api["Live API"]
    api --> board["Research board"]
```

The default [source](concepts/sources.md) is Reflecks for VEXcode VR.
ZANY study logs come from INVITE's fork of ATLAS. The [cross-study login](concepts/sources.md#the-research-login)
currently requires the built-in Administrator. The Dashboard reads program events only. It has no Notebook reader.

## The five triggers

A trigger flags a pattern. Review the student's work to understand it.
The engine compares consecutive programs on the same playground.

| Trigger | When it appears |
| --- | --- |
| Wheel-spinning | Six unchanged reruns |
| Resilience | An edit after at least four unchanged reruns |
| Inactive | Four minutes without an event |
| Explorer | An edit distance of 13 or more in one comparison |
| Step-by-Step | Six successive edits by default, five on Coral Reef Cleanup or three on Rover Rescue |

[Read the run track](guides/using-the-dashboard.md#reading-the-run-track) to see what counts as an edit.

## Where to go next

<div class="grid cards" markdown>

-   :material-rocket-launch:{ .lg .middle } **[Quickstart](quickstart.md)**

    ---

    Run a local board and track a test student.

-   :material-monitor:{ .lg .middle } **[Using the Dashboard](guides/using-the-dashboard.md)**

    ---

    Read student cards, manage alerts and export notes.

-   :material-sitemap:{ .lg .middle } **[Architecture](concepts/architecture.md)**

    ---

    Follow an event from the source to the board.

-   :material-code-tags:{ .lg .middle } **[API reference](reference/api.md)**

    ---

    Look up routes, fields and examples.

</div>
