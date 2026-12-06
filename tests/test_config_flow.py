"""Exercise configuration logic with minimal HA/voluptuous test doubles.

Not a real HA frontend or selector compatibility test.
"""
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
        return importlib.import_module('bridge_flow_test.config_flow')

flow=load()

class ConfigTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass=types.SimpleNamespace(config=types.SimpleNamespace(latitude=44,longitude=20,external_url='https://ha.example'),states=types.SimpleNamespace(get=lambda entity:object() if entity=='script.status' else None),config_entries=types.SimpleNamespace(async_entries=lambda domain:[]))
        self.values={'name':'Status','base_url':'https://ha.example/','script_entity':'script.status','location_mode':'inside','location':{'latitude':44,'longitude':20,'radius':200},'cooldown_seconds':0}
    async def test_new_flow_direct(self):
        f=flow.CarwingsConfigFlow(); f.hass=self.hass
        result=await f.async_step_user(); self.assertEqual(result['type'],'form'); self.assertEqual(result['step_id'],'user')
        fields={k.name for k in result['data_schema']}; self.assertIn('icon_file',fields); self.assertIn('location',fields); self.assertNotIn('automation',fields)
        result=await f.async_step_user(self.values); self.assertEqual(result['step_id'],'url')
        result=await f.async_step_url({}); self.assertEqual(result['data']['kind'],'script'); self.assertFalse(result['data']['live_enabled']); self.assertEqual(len(result['data']['token']),64)
    async def test_edit_preserves_rotated_token_and_icon(self):
        f=flow.ChannelOptions(); f.hass=self.hass
        f.config_entry=types.SimpleNamespace(data={'name':'Status','token':'old','kind':'script'}, options={'token':'rotated','icon_data':'custom','live_enabled':True})
        values={k:v for k,v in self.values.items() if k!='name'}
        result=await f.async_step_edit({**values,'live_enabled':False})
        self.assertEqual(result['data']['token'],'rotated'); self.assertEqual(result['data']['icon_data'],'custom'); self.assertFalse(result['data']['live_enabled'])
        result=await f.async_step_edit({**values,'reset_icon':True}); self.assertEqual(result['data']['icon_data'],'')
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
