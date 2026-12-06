"""Exercise configuration logic with minimal HA/voluptuous test doubles.

Not a real HA frontend or selector compatibility test.
"""
import base64
import importlib
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

root = pathlib.Path(__file__).resolve().parents[1] / 'custom_components' / 'carwings_bridge'

class Flow:
    def __init_subclass__(cls, **kwargs): super().__init_subclass__()
    def async_create_entry(self, **kwargs): return {'type':'create_entry', **kwargs}
    def async_show_form(self, **kwargs): return {'type':'form', **kwargs}
    def async_show_menu(self, **kwargs): return {'type':'menu', **kwargs}
    def async_abort(self, **kwargs): return {'type':'abort', **kwargs}

class Selector:
    def __init__(self, *args, **kwargs): self.args=args; self.kwargs=kwargs

class Selectors(types.ModuleType):
    def __getattr__(self, name):
        if name == 'NumberSelectorMode': return types.SimpleNamespace(BOX='box')
        if name.startswith('__'): raise AttributeError(name)
        return Selector

class Key:
    def __init__(self, name, **kwargs): self.name=name; self.kwargs=kwargs
    def __hash__(self): return hash(self.name)


def load():
    pkg = types.ModuleType('bridge_flow_test'); pkg.__path__=[str(root)]
    vol=types.ModuleType('voluptuous'); vol.Required=Key; vol.Optional=Key; vol.Schema=lambda d:d
    ha=types.ModuleType('homeassistant'); ha.config_entries=types.SimpleNamespace(ConfigFlow=Flow, OptionsFlow=Flow)
    helpers=types.ModuleType('homeassistant.helpers'); helpers.selector=Selectors('selector')
    core=types.ModuleType('homeassistant.core'); core.callback=lambda f:f
    upload=types.ModuleType('homeassistant.components.file_upload'); upload.process_uploaded_file=lambda *args:None
    with patch.dict(sys.modules,{'bridge_flow_test':pkg,'voluptuous':vol,'homeassistant':ha,'homeassistant.helpers':helpers,'homeassistant.core':core,'homeassistant.components':types.ModuleType('homeassistant.components'),'homeassistant.components.file_upload':upload}):
        loaded = importlib.import_module('bridge_flow_test.config_flow')
        loaded._test_preview = importlib.import_module('bridge_flow_test.preview')
        return loaded

flow=load()

class ConfigTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass=types.SimpleNamespace(data={},config=types.SimpleNamespace(latitude=44,longitude=20,external_url='https://ha.example'),states=types.SimpleNamespace(get=lambda entity:object() if entity=='script.status' else None),config_entries=types.SimpleNamespace(async_entries=lambda domain:[]))
        self.values={'name':'Status','base_url':'https://ha.example/','script_entity':'script.status','location_mode':'inside','location':{'latitude':44,'longitude':20,'radius':200},'cooldown_seconds':0}
    async def test_new_flow_direct(self):
        f=flow.CarwingsConfigFlow(); f.hass=self.hass
        result=await f.async_step_user(); self.assertEqual(result['type'],'form'); self.assertEqual(result['step_id'],'user')
        fields={k.name for k in result['data_schema']}; self.assertNotIn('icon_file',fields); self.assertNotIn('location',fields); self.assertNotIn('automation',fields)
        result=await f.async_step_user({k:v for k,v in self.values.items() if k not in ('location','location_mode')}); self.assertEqual(result['step_id'],'url')
        result=await f.async_step_url({}); self.assertEqual(result['data']['kind'],'script'); self.assertFalse(result['data']['live_enabled']); self.assertEqual(len(result['data']['token']),64); self.assertEqual(result['data']['location_mode'],'disabled')
    async def test_edit_preserves_rotated_token_and_icon(self):
        f=flow.ChannelOptions(); f.hass=self.hass
        f.config_entry=types.SimpleNamespace(data={'name':'Status','token':'old','kind':'script'}, options={'token':'rotated','icon_data':'custom','live_enabled':True})
        values={k:v for k,v in self.values.items() if k!='name'}
        result=await f.async_step_edit({**values,'live_enabled':False})
        self.assertEqual(result['data']['token'],'rotated'); self.assertEqual(result['data']['icon_data'],'custom'); self.assertFalse(result['data']['live_enabled'])
        result=await f.async_step_icon({'icon_action':'reset'}); self.assertEqual(result['step_id'],'icon_reset')
        result=await f.async_step_icon_reset({}); self.assertEqual(result['data']['icon_data'],''); self.assertEqual(result['data']['token'],'rotated'); self.assertTrue(result['data']['live_enabled'])
    async def test_legacy_edit_never_arms(self):
        f=flow.ChannelOptions(); f.hass=self.hass
        f.config_entry=types.SimpleNamespace(data={'name':'Legacy','token':'old','kind':'command','live_enabled':True}, options={})
        values={k:v for k,v in self.values.items() if k!='name'}
        result=await f.async_step_edit({**values,'live_enabled':True,'confirm_live':True})
        self.assertEqual(result['data']['kind'],'script'); self.assertEqual(result['data']['token'],'old'); self.assertFalse(result['data']['live_enabled'])
    async def test_validation(self):
        for changes,key in (({'location_mode':'other'},'location_mode'),({'location':{'latitude':100,'longitude':20,'radius':10}},'location'),({'script_entity':'script.reload'},'script_entity'),({'base_url':'http://ha.example'},'base_url'),({'cooldown_seconds':1.5},'cooldown_seconds'),({'live_enabled':True},'confirm_live'),({'icon_file':'id','reset_icon':True},'icon_file')):
            with self.subTest(key=key):
                _,errors=await flow.prepare(self.hass,{**self.values,**changes}); self.assertIn(key,errors)
    async def test_upload_error(self):
        async def executor(*args): raise ValueError('invalid upload')
        self.hass.async_add_executor_job=executor
        _,errors=await flow.prepare(self.hass,{**self.values,'icon_file':'bad'}); self.assertEqual(errors,{'icon_file':'invalid_icon'})

    def options_flow(self):
        f=flow.ChannelOptions(); f.hass=self.hass
        f.config_entry=types.SimpleNamespace(data={**self.values,'token':'old','kind':'script','live_enabled':True,'icon_data':''},options={'token':'rotated'})
        return f

    async def test_menu_and_compact_edit(self):
        f=self.options_flow(); r=await f.async_step_init(); self.assertIn('icon',r['menu_options']); self.assertIn('location',r['menu_options']); self.assertEqual(r['description_placeholders']['location'],'Inside 200 m')
        r=await f.async_step_edit(); fields={k.name for k in r['data_schema']}; self.assertNotIn('location',fields); self.assertNotIn('icon_file',fields)
        r=await f.async_step_edit({'base_url':'https://ha.example','script_entity':'script.status','cooldown_seconds':10,'live_enabled':True,'confirm_live':True}); self.assertEqual(r['data']['location_mode'],'inside'); self.assertEqual(r['data']['token'],'rotated')

    async def test_location_flow(self):
        f=self.options_flow(); r=await f.async_step_location(); self.assertEqual({k.name for k in r['data_schema']},{'location_mode'})
        r=await f.async_step_location({'location_mode':'outside'}); self.assertEqual(r['step_id'],'location_point')
        r=await f.async_step_location_point({'location':{'latitude':91,'longitude':20,'radius':10}}); self.assertIn('location',r['errors'])
        r=await f.async_step_location_point({'location':{'latitude':44,'longitude':20,'radius':123}}); self.assertEqual(r['data']['location_mode'],'outside'); self.assertEqual(r['data']['location']['radius'],123); self.assertTrue(r['data']['live_enabled']); self.assertEqual(r['data']['token'],'rotated')
        r=await f.async_step_location({'location_mode':'disabled'}); self.assertEqual(r['data']['location_mode'],'disabled'); self.assertEqual(r['data']['location'],self.values['location'])

    async def test_preview_and_replace(self):
        preview = flow._test_preview
        DEFAULT_ICON = flow.DEFAULT_ICON
        f=self.options_flow(); r=await f.async_step_icon(); desc=r['description_placeholders']; self.assertEqual(desc['icon_status'],'Default icon')
        key=desc['preview_url'].split('/')[-1]; self.assertNotIn('rotated',desc['preview_url']); self.assertEqual(preview.get_preview(self.hass,key),DEFAULT_ICON)
        self.assertIsNone(preview.get_preview(self.hass,'bad'))
        with patch.object(preview.time,'monotonic',return_value=preview.time.monotonic()+601): self.assertIsNone(preview.get_preview(self.hass,key))
        self.assertEqual((await f.async_step_icon({'icon_action':'keep'}))['type'],'abort')
        r=await f.async_step_icon({'icon_action':'replace'}); self.assertEqual(r['step_id'],'icon_upload')
        async def bad(*args): raise ValueError('bad')
        self.hass.async_add_executor_job=bad
        r=await f.async_step_icon_upload({'icon_file':'bad'}); self.assertIn('icon_file',r['errors'])
        async def good(*args): return base64.b64encode(DEFAULT_ICON).decode()
        self.hass.async_add_executor_job=good
        r=await f.async_step_icon_upload({'icon_file':'good'}); self.assertEqual(r['step_id'],'icon_confirm'); self.assertEqual(r['description_placeholders']['icon_status'],'Custom icon')
        self.assertEqual(f.current()['icon_data'],'')
        r=await f.async_step_icon_confirm({}); self.assertEqual(r['data']['icon_data'],await good()); self.assertEqual(r['data']['token'],'rotated'); self.assertTrue(r['data']['live_enabled'])

    async def test_preview_cache_bound(self):
        preview = flow._test_preview
        for _ in range(preview.MAX_PREVIEWS+10): preview.preview_details(self.hass,{})
        self.assertEqual(len(self.hass.data[flow.DOMAIN]['icon_previews']),preview.MAX_PREVIEWS)
