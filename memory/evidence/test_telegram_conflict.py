import asyncio, io, sys
sys.path.insert(0, r"C:\Users\rishu\Desktop\AutoCua-main")
from telegram.error import Conflict, NetworkError
from WinGent.windows.remote_connection.telegram import service


class FakeUpdater:
    def __init__(self):
        self.cb = None
        self.running = False
        self.stop_calls = 0

    async def start_polling(self, **kw):
        self.cb = kw.get("error_callback")
        self.running = True

    async def stop(self):
        self.stop_calls += 1
        self.running = False


class FakeApp:
    def __init__(self):
        self.updater = FakeUpdater()
        self.running = False
        self.initialized = False
        self.stop_calls = 0
        self.shutdown_calls = 0

    async def initialize(self):
        self.initialized = True

    async def start(self):
        self.running = True

    async def stop(self):
        self.stop_calls += 1
        self.running = False

    async def shutdown(self):
        self.shutdown_calls += 1


async def noop_post_init(tg_app):
    pass


service._post_init = noop_post_init


async def scenario():
    fake = FakeApp()
    runtime = service._new_runtime("test-token", service._BOT_EPOCH)
    err = io.StringIO()
    old = sys.stderr
    sys.stderr = err
    try:
        task = asyncio.create_task(service._run_bot_until_stopped(fake, runtime))
        await asyncio.sleep(0.1)
        fake.updater.cb(Conflict("terminated by other getUpdates request; make sure that only one bot instance is running"))
        fake.updater.cb(Conflict("again"))
        fake.updater.cb(NetworkError("timed out"))
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        out = err.getvalue()
        assert fake.initialized, "initialize not called"
        assert fake.updater.stop_calls == 1, fake.updater.stop_calls
        assert fake.stop_calls == 1, fake.stop_calls
        assert fake.shutdown_calls == 1, fake.shutdown_calls
        assert not runtime.get("polling"), runtime.get("polling")
        return out
    finally:
        sys.stderr = old


async def scenario_stop_event():
    """stop_bot-style wake via stop_event + async_stop ends the runner cleanly
    without cancelling the task."""
    fake = FakeApp()
    runtime = service._new_runtime("test-token", service._BOT_EPOCH)
    task = asyncio.create_task(service._run_bot_until_stopped(fake, runtime))
    await asyncio.sleep(0.1)
    runtime["stop_event"].set()
    service._wake_runtime(runtime)
    await asyncio.wait_for(task, timeout=3)
    assert fake.updater.stop_calls == 1 and fake.stop_calls == 1 and fake.shutdown_calls == 1, (
        fake.updater.stop_calls, fake.stop_calls, fake.shutdown_calls)
    assert not runtime.get("polling"), runtime.get("polling")


out = asyncio.run(scenario())
assert out.count("another Telegram poller is using this bot") == 1, repr(out)
assert "Telegram polling error (NetworkError)" in out, repr(out)
assert "Traceback" not in out and "Exception happened while polling" not in out, repr(out)
asyncio.run(scenario_stop_event())
print("CONFLICT_CALLBACK_OK")
print(repr(out))
