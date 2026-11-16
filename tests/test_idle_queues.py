import threading
import time
from unittest.mock import Mock

from app import storage as s
from app.worker import Worker
from app.model_manager import ModelManager

def test_empty_voice_queue_waits_for_an_event_and_wakes_immediately(data,monkeypatch):
    worker=Worker();scanned=threading.Event();observed=[]
    wait=worker.wake.wait
    def blocking(timeout=None):
        observed.append(timeout);scanned.set();return wait(timeout)
    monkeypatch.setattr(worker.wake,'wait',blocking)
    spy=Mock(wraps=s.job_ids);monkeypatch.setattr(s,'job_ids',spy)
    worker.start()
    try:
        assert scanned.wait(2)
        first=spy.call_count;time.sleep(.08)
        assert spy.call_count==first and observed==[None]
        scanned.clear();worker.wake.set()
        assert scanned.wait(2) and spy.call_count>first
    finally:worker.stop()

def test_model_queue_without_pending_retry_does_not_poll_sqlite(data,monkeypatch):
    manager=ModelManager();observed=[]
    def wait(timeout=None):observed.append(timeout);manager.stop_event.set()
    monkeypatch.setattr(manager.wake,'wait',wait)
    spy=Mock(wraps=s.listing);monkeypatch.setattr(s,'listing',spy)
    manager.loop()
    assert observed==[None] and spy.call_count==1

def test_model_download_retry_waits_for_its_real_deadline(data,monkeypatch):
    manager=ModelManager();manager._record('omnivoice',status='failed',retry_at=time.time()+60)
    observed=[]
    def wait(timeout=None):observed.append(timeout);manager.stop_event.set()
    monkeypatch.setattr(manager.wake,'wait',wait)
    manager.loop()
    assert len(observed)==1 and 55<observed[0]<=60


def test_stop_during_wakeup_reset_never_leaves_an_idle_thread_waiting(data,monkeypatch):
    for engine in (Worker(),ModelManager()):
        waited=Mock()
        monkeypatch.setattr(engine.wake,'clear',engine.stop_event.set)
        monkeypatch.setattr(engine.wake,'wait',waited)
        engine.loop()
        waited.assert_not_called()
