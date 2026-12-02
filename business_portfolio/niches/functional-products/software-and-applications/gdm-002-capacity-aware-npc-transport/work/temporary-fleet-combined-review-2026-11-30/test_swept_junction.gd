extends SceneTree
const Dispatcher = preload("res://physical_vehicle_dispatcher.gd")
func _initialize() -> void:
	call_deferred("run")
func run() -> void:
	var world := Node3D.new()
	root.add_child(world)
	var dispatcher = Dispatcher.new()
	dispatcher.reservation_radius = 4.0
	world.add_child(dispatcher)
	dispatcher.set_physics_process(false)
	var a := AnimatableBody3D.new()
	var b := AnimatableBody3D.new()
	a.position = Vector3(-6,0,0)
	b.position = Vector3(0,0,-6)
	world.add_child(a)
	world.add_child(b)
	var route_a: Array[Vector3] = [Vector3(-6,0,0),Vector3(6,0,0)]
	var route_b: Array[Vector3] = [Vector3(0,0,-6),Vector3(0,0,6)]
	var ok: bool = dispatcher.register_vehicle("a",a,route_a,120.0,1)
	ok = dispatcher.register_vehicle("b",b,route_b,120.0,2) and ok
	ok = dispatcher.dispatch("a") and dispatcher.dispatch("b") and ok
	dispatcher._physics_process(0.1)
	await physics_frame
	var first_moved := a.position.distance_to(route_a[0]) > 1.0
	var second_moved := b.position.distance_to(route_b[0]) > 1.0
	ok = first_moved and not second_moved and ok
	dispatcher._physics_process(0.1)
	await physics_frame
	ok = b.position.distance_to(route_b[1]) < 0.1 and ok
	print("Swept junction reservation: ","PASS" if ok else "FAIL")
	world.queue_free()
	await process_frame
	quit(0 if ok else 1)
