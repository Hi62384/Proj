# Installation and first steps

**INTERNAL DRAFT — NOT FOR CUSTOMER DISTRIBUTION.** The exact package, license and supported release configuration have not been approved. These instructions describe only the current private QA candidate.

## Install in a Godot 4 project

1. Copy the reviewed candidate's `addons/transit_coordinator` directory into your project at `res://addons/transit_coordinator/`.
2. The runtime coordinator can be used without the editor helper. To enable the optional stop-marker helper, open **Project → Project Settings → Plugins** and enable **Transit Coordinator Tools**.
3. Add a `Node3D` to a 3D scene, attach `res://addons/transit_coordinator/editor/stop_marker.gd`, and set its **Stop Id** in the Inspector. The marker is a visual authoring aid; it does not create a graph stop or map an ID to a world location.
4. In the game configuration, use the same stop ID. The game must map IDs to actual scene locations and verify physical passenger/vehicle state before acknowledging movement.
5. Copy the candidate's `examples` folder if you want to run its sample scripts. Read `API.md` first to understand the tick order and acknowledgment contract.

## Run the reviewed examples

From a Godot command line, substitute the absolute path to your project:

```text
godot --headless --path <project> --script res://examples/quickstart.gd
godot --headless --path <project> --script res://examples/physical_transfer.gd
godot --headless --path <project> --script res://examples/cooperative_avoidance/run.gd
godot --headless --path <project> --script res://examples/mapped_physical_dispatch.gd
```

The quickstart simulates acknowledgments and moves no bodies. The physical and dispatch examples use fixed, game-owned controllers/routes. The cooperative-yield example demonstrates one bounded two-passenger case. None supplies general pathfinding, collision avoidance, vehicle motion or production-game integration.

## Remove

Disable **Transit Coordinator Tools** in Project Settings → Plugins before removing the copied add-on. Removing the folder also removes runtime scripts; back up and migrate scenes and code that reference them first.

## Before release

Revalidate these steps against the final rights-cleared file list and selected Godot version. The reviewed candidate is an internal QA artifact; these draft instructions are not a license or authorization to distribute it.
