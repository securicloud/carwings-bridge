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

class ScriptTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = types.SimpleNamespace(states=States(), services=types.SimpleNamespace(
            async_call=AsyncMock(), has_service=lambda d,s: d=='script' and s in ('open','close','status')))
        self.hass.states.values.update({'script.open':'off','script.close':'off','script.status':'off'})
        self.config = {'kind':'script','name':'Open gate','script_entity':'script.open','icon':'open',
                       'cooldown_group':'gate','cooldown_seconds':30,'live_enabled':True}
        self.last = {}; self.running = set()
        self.result = {'title1':'Gate','title2':'Opening','tts':'Opening the gate.'}
        self.hass.services.async_call.return_value = self.result
    def channel(self, **overrides):
        return runtime.Channel(self.hass,{**self.config,**overrides},self.last,self.running)
    async def request(self,ch,method='POST',**query):
        return await ch.handle(self.hass,'secret',types.SimpleNamespace(method=method,query=query))
    async def msg(self,ch): return json.loads((await self.request(ch)).body)[0]
    async def test_direct_response(self):
        result = await self.msg(self.channel())
        self.assertEqual(result,{**self.result,'bell':False,'save':False})
        self.assertNotIn('bell',self.result)
        self.hass.services.async_call.assert_awaited_once_with('script','open',{},blocking=True,return_response=True)
    async def test_dry_and_get(self):
        ch=self.channel(live_enabled=False)
        self.assertIn('Test only',(await self.msg(ch))['title2'])
        ch=self.channel()
        self.assertEqual((await self.request(ch,'GET',favicon='1')).content_type,'image/png')
        self.assertEqual((await self.request(ch,'GET')).status,405)
        self.hass.services.async_call.assert_not_called()
    async def test_shared_cooldown(self):
        await self.msg(self.channel())
        self.assertIn('cooldown',(await self.msg(self.channel(script_entity='script.close')))['title2'])
        self.assertEqual(self.hass.services.async_call.await_count,1)
    async def test_read_only_independent(self):
        await self.msg(self.channel())
        ch=self.channel(script_entity='script.status',cooldown_group='',cooldown_seconds=0)
        await self.msg(ch); await self.msg(ch)
        self.assertEqual(self.hass.services.async_call.await_count,3)
    async def test_concurrent(self):
        import asyncio
        started=asyncio.Event(); finish=asyncio.Event()
        async def call(*args,**kwargs):
            started.set(); await finish.wait(); return self.result
        self.hass.services.async_call.side_effect=call
        task=asyncio.create_task(self.msg(self.channel(cooldown_seconds=0)))
        await started.wait()
        try:
            self.assertEqual((await self.msg(self.channel(script_entity='script.close',cooldown_seconds=0)))['title2'],'Script already running')
        finally:
            finish.set(); await task
        self.assertFalse(self.running)
    async def test_bad_response_does_not_retry(self):
        self.hass.services.async_call.return_value=None
        self.assertEqual((await self.msg(self.channel()))['title2'],'Invalid script response')
        self.assertEqual(self.hass.services.async_call.await_count,1)
        self.assertFalse(self.running)
    async def test_error_does_not_retry(self):
        self.hass.services.async_call.side_effect=RuntimeError('test')
        self.assertEqual((await self.msg(self.channel()))['title2'],'Script failed')
        self.assertEqual(self.hass.services.async_call.await_count,1)
        self.assertFalse(self.running)
    async def test_unavailable(self):
        for entity in ('script.missing','script.turn_on','automation.open'):
            self.assertEqual((await self.msg(self.channel(script_entity=entity)))['title2'],'Script unavailable')
        self.hass.services.async_call.assert_not_called()
    def test_protocol(self):
        second={'title1':'Second','title2':'Value','onscreen':'Details','tts':'<speak>Hi</speak>','bell':True,'save':True,'map_point':{'lat':44,'lon':20},'phone_number':'+12345','img_base64':''}
        self.assertEqual(runtime.script_slides({'slides':[self.result,second]})[1],second)
        for result in (None,{}, {'slides':[]}, {'slides':[self.result]*3}, {**self.result,'title1':'x'*33}, {**self.result,'bell':'false'}, {**self.result,'map_point':{'lat':100,'lon':0}}, {**self.result,'img_base64':'garbage'}, {**self.result,'unexpected':1}):
            with self.subTest(result=result), self.assertRaises(ValueError): runtime.script_slides(result)
    def test_icon_size(self):
        import struct
        for icon in runtime.ICONS.values():
            self.assertEqual(struct.unpack('>II',icon[16:24]),(30,30))
            self.assertLessEqual(len(icon),1800)
