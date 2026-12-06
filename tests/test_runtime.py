"""Exercise the HTTP handler without HA, using fakes."""
import importlib
import json
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

root = pathlib.Path(__file__).resolve().parents[1] / 'custom_components' / 'carwings_bridge'
pkg = types.ModuleType('bridge_test')
pkg.__path__ = [str(root)]
sys.modules[pkg.__name__] = pkg
runtime = importlib.import_module('bridge_test.runtime')

class States:
    def __init__(self): self.values = {'binary_sensor.gate':'off', 'automation.open':'on', 'automation.close':'on'}
    def get(self, entity):
        return types.SimpleNamespace(state=self.values[entity]) if entity in self.values else None
    def is_state(self, entity, state): return self.values.get(entity) == state

class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = types.SimpleNamespace(states=States(), services=types.SimpleNamespace(async_call=AsyncMock()))
        self.config = {'kind':'command','name':'Open gate','state_entity':'binary_sensor.gate','automation':'automation.open','required_state':'off','label_off':'Closed','label_on':'Opened','icon':'open'}
        self.last = {}
    def channel(self, **overrides): return runtime.Channel(self.hass, {**self.config, **overrides}, self.last)
    async def request(self, channel, method='POST', **query):
        return await channel.handle(self.hass, 'secret', types.SimpleNamespace(method=method, query=query))
    async def msg(self, channel): return json.loads((await self.request(channel)).body)[0]
    async def test_status(self):
        self.assertEqual((await self.msg(self.channel(kind='status')))['title2'], 'Closed')
        self.hass.states.values['binary_sensor.gate']='on'
        self.assertEqual((await self.msg(self.channel(kind='status')))['title2'], 'Opened')
        self.hass.services.async_call.assert_not_called()
    async def test_dry_run(self):
        ch=self.channel(); self.assertIn('request 1',(await self.msg(ch))['title2']); self.assertIn('request 2',(await self.msg(ch))['title2']); self.hass.services.async_call.assert_not_called()
    async def test_get_safe(self):
        ch=self.channel(live_enabled=True); res=await self.request(ch,'GET',favicon='1'); self.assertEqual(res.content_type,'image/png'); self.assertLess(len(res.body),1800); self.assertEqual((await self.request(ch,'GET')).status,405); self.assertEqual(ch.count,0); self.hass.services.async_call.assert_not_called()
    async def test_live_and_cooldown(self):
        ch=self.channel(live_enabled=True); self.assertEqual((await self.msg(ch))['title2'],'Command requested'); self.hass.services.async_call.assert_awaited_once_with('automation','trigger',{'entity_id':'automation.open','skip_condition':False},blocking=False)
        self.hass.states.values['binary_sensor.gate']='on'
        other=self.channel(name='Close gate',automation='automation.close',required_state='on',live_enabled=True)
        self.assertIn('cooldown',(await self.msg(other))['title2']); self.assertEqual(self.hass.services.async_call.await_count,1)
    async def test_wrong_unknown_missing(self):
        ch=self.channel(live_enabled=True)
        for value in ('on','unknown','unavailable'):
            self.hass.states.values['binary_sensor.gate']=value; self.assertNotEqual((await self.msg(ch))['title2'],'Command requested')
        del self.hass.states.values['binary_sensor.gate']; self.assertIn('unknown',(await self.msg(ch))['title2']); self.hass.services.async_call.assert_not_called()
    async def test_disabled_automation(self):
        self.hass.states.values['automation.open']='off'; self.assertIn('disabled',(await self.msg(self.channel(live_enabled=True)))['title2']); self.hass.services.async_call.assert_not_called()
    async def test_unload(self):
        ch=self.channel(live_enabled=True); ch.active=False; self.assertEqual((await self.request(ch)).status,404); self.hass.services.async_call.assert_not_called()
    async def test_service_failure(self):
        self.hass.services.async_call.side_effect=RuntimeError('test'); self.assertEqual((await self.msg(self.channel(live_enabled=True)))['title2'],'Command failed')
