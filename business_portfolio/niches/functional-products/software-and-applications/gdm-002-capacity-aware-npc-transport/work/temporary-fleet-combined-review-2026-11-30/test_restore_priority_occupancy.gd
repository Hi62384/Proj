extends SceneTree
const Dispatcher = preload("res://physical_vehicle_dispatcher.gd")
var failures := 0
func check(condition: bool, label: String) -> void:
	if not condition:
		failures += 1
		printerr("FAIL: ", label)
func _initialize() -> void:
	call_deferred("run")
func run() -> void:
	var world := Node3D.new()
	root.add_child(world)
	var dispatcher = Dispatcher.new()
	dispatcher.reservation_radius = 4.0
	world.add_child(dispatcher)
	dispatcher.set_physics_process(false)
	var inside := AnimatableBody3D.new()
	inside.position = Vector3.ZERO
	world.add_child(inside)
	var approaching := AnimatableBody3D.new()
	approaching.position = Vector3(0,0,-4.65)
	world.add_child(approaching)
	var inside_route: Array[Vector3] = [Vector3(-8,0,0),Vector3(8,0,0)]
	var approaching_route: Array[Vector3] = [Vector3(0,0,-8),Vector3(0,0,8)]
	check(dispatcher.register_vehicle("inside",inside,inside_route,3.0,2),"register occupant")
	check(dispatcher.register_vehicle("approaching",approaching,approaching_route,20.0,1),"register higher-priority arrival")
	check(dispatcher.dispatch("inside") and dispatcher.dispatch("approaching"),"dispatch both")
	var snapshot: Dictionary = dispatcher.save_snapshot()
	approaching.position = Vector3(0,0,-3.9)
	await physics_frame
	check(not dispatcher.restore_snapshot(snapshot),"reject ambiguous occupied junction")
	check(dispatcher.save_snapshot() == snapshot,"ambiguous restore leaves coordinator state untouched")
	inside.position = Vector3(4.25,0,0)
	approaching.position = Vector3(0,0,-4.25)
	await physics_frame
	check(not dispatcher.restore_snapshot(snapshot),"reject ambiguous release-band occupancy")
	check(dispatcher.save_snapshot() == snapshot,"release-band rejection leaves coordinator state untouched")
	inside.position = Vector3.ZERO
	approaching.position = Vector3(0,0,-4.65)
	await physics_frame
	check(dispatcher.restore_snapshot(snapshot),"restore crossing state")
	var overlap := false
	for i in range(180):
		dispatcher._physics_process(0.05)
		await physics_frame
		if absf(inside.position.x - approaching.position.x) < 2.0 and absf(inside.position.z - approaching.position.z) < 2.0:
			overlap = true
	check(not overlap,"restored junction occupant stays protected from higher-priority arrival")
	print("Restored junction occupancy: ","PASS" if failures == 0 else "FAIL"," (",failures," failures)")
	world.queue_free()
	await process_frame
	quit(0 if failures == 0 else 1)
