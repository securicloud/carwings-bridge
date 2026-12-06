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

class Content:
    def __init__(self, body): self.body = body
    async def iter_chunked(self, size):
        for i in range(0, len(self.body), size):
            yield self.body[i:i+size]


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
    async def request(self,ch,method='POST',body=b'{}',**query):
        return await ch.handle(self.hass,'secret',types.SimpleNamespace(method=method,query=query,content=Content(body)))
    async def msg(self,ch): return json.loads((await self.request(ch)).body)[0]
    async def test_direct_response(self):
        result = await self.msg(self.channel())
        self.assertEqual(result,{**self.result,'bell':False,'save':False})
        self.assertNotIn('bell',self.result)
        self.hass.services.async_call.assert_awaited_once_with('script','open',{'carwings':{}},blocking=True,return_response=True)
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
        from bridge_test.icons import DEFAULT_ICON
        for icon in (DEFAULT_ICON,):
            self.assertEqual(struct.unpack('>II',icon[16:24]),(30,30))
            self.assertLessEqual(len(icon),1800)

    async def test_retired_channels(self):
        for kind in ('status','command'):
            self.assertEqual((await self.msg(self.channel(kind=kind)))['title2'],'Channel retired')
        self.hass.services.async_call.assert_not_called()
    async def test_inactive(self):
        ch=self.channel(); ch.active=False
        self.assertEqual((await self.request(ch)).status,404)
        self.hass.services.async_call.assert_not_called()
    async def test_vehicle_variables(self):
        payload={'lat':44.0,'lon':'20.0','speed':'err','car_status':'stop','lang':'en','untrusted':{'script':'other'}}
        await self.request(self.channel(),body=json.dumps(payload).encode())
        self.hass.services.async_call.assert_awaited_once_with('script','open',{'carwings':{'lat':44.0,'lon':20.0,'speed':'err','car_status':'stop','lang':'en'}},blocking=True,return_response=True)
    async def test_invalid_requests(self):
        for body in (b'[]',b'no',b'{' + b' '*16384 + b'}',b'\xff'):
            self.assertEqual(json.loads((await self.request(self.channel(),body=body)).body)[0]['title2'],'Invalid CARWINGS request')
        self.hass.services.async_call.assert_not_called()
    async def test_location_matrix(self):
        ref={'latitude':44,'longitude':20,'radius':200}
        for mode in ('inside','outside','disabled'):
            for point,expected in (({'lat':44,'lon':20},mode!='outside'),({'lat':44.01,'lon':20},mode!='inside'),({},mode=='disabled'),({'lat':True,'lon':20},mode=='disabled'),({'lat':'nan','lon':20},mode=='disabled'),({'lat':91,'lon':20},mode=='disabled')):
                with self.subTest(mode=mode, point=point):
                    self.hass.services.async_call.reset_mock(); self.last.clear()
                    ch=self.channel(location_mode=mode,location=ref)
                    await self.request(ch,body=json.dumps(point).encode())
                    self.assertEqual(self.hass.services.async_call.await_count,int(expected))
    async def test_test_mode_location(self):
        ch=self.channel(live_enabled=False,location_mode='inside',location={'latitude':44,'longitude':20,'radius':200})
        self.assertEqual((await self.msg(ch))['title2'],'Vehicle location unavailable')
        res=await self.request(ch,body=b'{"lat":44,"lon":20}')
        self.assertIn('Location permitted',json.loads(res.body)[0]['title3'])
        self.hass.services.async_call.assert_not_called()
    def test_boundary_and_antimeridian(self):
        from bridge_test.location import check_location,distance_m
        d=distance_m(0,179.999,0,-179.999)
        self.assertAlmostEqual(d,222.39,places=1)
        cfg={'location_mode':'inside','location':{'latitude':0,'longitude':179.999,'radius':d}}
        self.assertIsNone(check_location(cfg,{'lat':0,'lon':-179.999})[0])
        cfg['location_mode']='outside'
        self.assertIsNotNone(check_location(cfg,{'lat':0,'lon':-179.999})[0])
        cfg['location']['radius']=0
        self.assertEqual(check_location(cfg,{'lat':0,'lon':0})[0],'Invalid reference location')
    def test_icon_upload(self):
        import io,base64
        from PIL import Image
        from bridge_test.icons import optimize_icon,icon_from_settings,DEFAULT_ICON
        for fmt in ('PNG','JPEG'):
            out=io.BytesIO(); Image.effect_noise((500,200),100).convert('RGB').save(out,format=fmt)
            b=optimize_icon(out.getvalue()); self.assertLessEqual(len(b),1800)
            self.assertEqual(Image.open(io.BytesIO(b)).size,(30,30))
            self.assertEqual(icon_from_settings({'icon_data':base64.b64encode(b).decode()}),b)
        self.assertEqual(icon_from_settings({'icon':'open'}),DEFAULT_ICON)
        for bad in (b'',b'not an image',b'0'*(5*1024*1024+1)):
            with self.assertRaises((ValueError,OSError)): optimize_icon(bad)
