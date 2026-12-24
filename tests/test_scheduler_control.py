from nail_media.repository.scheduler_control import SchedulerControl
from nail_media.repository.task_store import TaskStore
from nail_media.task.orchestrator import run_cycle

def test_stop_gate_persistent(tmp_path):
    control = SchedulerControl(tmp_path)
    store = TaskStore(control.path)
    store.register([{"id":"a"}])
    assert not store.claim("a",scheduled=True)
    control.set_enabled(True)
    assert store.claim("a",scheduled=True)
    control.set_enabled(False)
    assert not SchedulerControl(tmp_path).enabled()
    store.finish("a","success",24)

def test_stop_finishes_current_without_claiming_next(tmp_path):
    control = SchedulerControl(tmp_path)
    store = TaskStore(control.path)
    tasks = [{"id":x,"platform":"baidu","enabled":True,"interval_hours":24} for x in ("a","b")]
    store.register(tasks)
    control.set_enabled(True)
    def execute(task,root):
        control.set_enabled(False)
        return {"status":"success"}
    result = run_cycle(tasks,tmp_path,store,executor=execute,scheduled=True)
    assert [r["id"] for r in result]==["a"]
    assert {r["id"]:r["status"] for r in store.rows()}=={"a":"success","b":"pending"}

def test_manual_claim_independent_of_scheduler(tmp_path):
    control = SchedulerControl(tmp_path)
    store = TaskStore(control.path)
    store.register([{"id":"a"}])
    assert store.claim("a")
