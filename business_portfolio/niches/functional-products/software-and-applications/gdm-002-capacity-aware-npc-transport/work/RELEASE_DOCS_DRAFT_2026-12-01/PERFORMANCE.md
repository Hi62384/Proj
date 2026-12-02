# Performance scope and observed timing

**INTERNAL DRAFT — NOT A PERFORMANCE GUARANTEE.** These local observations are limited to constrained headless tests on one Windows x86-64 host. They do not specify an FPS target, supported passenger count, benchmark ranking or maximum workload.

The coordinator manages journey state and capacity. It does not move vehicles or provide a crowd-avoidance policy. The physical and cooperative-yield examples use small, fixed, game-owned controllers and routes. The host project supplies vehicle movement, navigation, collision handling, rendering, scene lifecycle and physical safety checks.

## Callback timing observations

Development fixtures exercised up to 20 passengers in constrained headless scenarios. In one Godot 4.4.1 run, an interval between physics callbacks reached 240.286 ms; a separate host-sampling follow-up recorded 133.2 ms in another 4.4.1 run. Other runs did not exceed 100 ms. Later adapter and timestamped-host diagnostics did not reproduce a gap over 100 ms. The cause remains unknown because host activity was not controlled or correlated closely enough to identify it.

These wall-clock callback intervals are not rendered FPS measurements. The later non-reproductions do not prove the issue is fixed or cannot recur; the earlier observations do not establish an add-on defect or a rendered hitch. No performance guarantee follows from these tests.

## Repeat timing recheck (internal evidence; not a buyer performance claim)

A 14-run headless repeat of the 20-passenger navigation/adapter scene on Godot 4.4.1, 4.5.2, 4.6.3 and 4.7.2 observed no callback interval above 100 ms; the maximum was 34.693 ms. The adapter callback was timed with a profiler-only wrapper, whose measured maxima ranged from 2.298 to 4.927 ms; this includes instrumentation overhead and is not add-on-only performance. The wrapper was removed from source comparison and the remaining adapter logic matched the exact QA candidate. Earlier runs recorded 133.167 ms and 240.286 ms on Godot 4.4.1; their cause remains unknown. The later runs reduce uncertainty but do not prove a fix, bound worst-case timing, measure rendered FPS, or establish a supported workload.

## Integration guidance

Profile the target game on its actual hardware with representative navigation, movement, collision, rendering and passenger workloads. Increase load gradually. Check physical arrival before acknowledging movement, and monitor stalled requests, occupied-seat retention, physics-step timing and rendered frame pacing. Preserve logs and a minimal reproduction for issues.

The support channel and any response/update commitment are not set in this draft; resolve them in the approved customer terms before release.
