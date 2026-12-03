/* Local UI acceptance; every HA/cloud response below is synthetic. */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
const require=createRequire(import.meta.url),{chromium}=require('playwright');
const version=JSON.parse(fs.readFileSync(new URL('../custom_components/resideo_native/manifest.json',import.meta.url),'utf8')).version;
const element='resideo-schedule-panel-'+version.replaceAll('.','-');
const moduleURL='/resideo_native/schedule-editor-'+version+'.js';
const screenshots=process.env.RESIDEO_UI_SCREENSHOTS || fileURLToPath(new URL('../test-results',import.meta.url));
fs.mkdirSync(screenshots,{recursive:true});
// Time fields are hour/minute selects (the HA macOS app crashes on <input type=time>).
const setTime=async(group,v)=>{const [h,m]=v.split(':');await group.locator('[data-part=h]').selectOption(h);await group.locator('[data-part=m]').selectOption(m);};
const timeOf=async group=>`${await group.locator('[data-part=h]').inputValue()}:${await group.locator('[data-part=m]').inputValue()}`;
const html=`<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'><style>body{margin:0;background:#f5f7fa;font-family:system-ui}${element}{--primary-color:#b51b2a;--text-primary-color:#fff}</style></head><body><${element}></${element}><script>customElements.define('resideo-schedule-panel',class PreviousSchedulePanel extends HTMLElement {});</script><script type='module'>
import '${moduleURL}';
import '/resideo_native/schedule-entity-${version}.js';
const DAYS=['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
const heat=()=>Object.fromEntries(DAYS.map(d=>[d,[{time:'07:15:00',temperature:19},{time:'22:00:00',temperature:16}]]));
const hot=()=>Object.fromEntries(DAYS.map(d=>[d,[{time:'07:00:00',state:'On'},{time:'08:00:00',state:'Off'},{time:'16:00:00',state:'On'},{time:'17:30:00',state:'Off'}]]));
const make=(days,kind='heating')=>({revision:'r0',days,schedule_kind:kind,schedule_type:'Timed',temperature_unit:kind==='heating'?'Celsius':null,temperature_limits:[5,35],write_supported:true,requires_full_week:false,requires_conversion:false,max_periods_per_day:6,schedule_controls_supported:kind==='heating',schedule_following:kind==='heating'?true:null,schedule_enabled:kind==='heating'?true:null,geofence_settings:null,verification_status:'verified'});
const stores={'climate.upstairs':make(heat()),'climate.downstairs':{...make({}),schedule_type:'Geofence',requires_conversion:true,requires_full_week:true,geofence_settings:{home_temperature:20,away_temperature:16,has_sleep:false}},'water_heater.hot_water':make(hot(),'hot_water'),'climate.other_account':make(heat())};
stores['climate.upstairs'].days.Tuesday=[];
window.__test={stores,calls:[],optionCalls:[],failNext:false,unconfirmedNext:false,failSidebarNext:false,options:JSON.parse(sessionStorage.getItem('resideo-options') || 'null') || {poll_interval:60,default_hold:'TemporaryHold',show_schedule_sidebar:false}};
const states=Object.fromEntries(Object.keys(stores).map(id=>[id,{
  entity_id:id, state:id.startsWith('water_heater.')?'auto':'heat',
  attributes:{friendly_name:id.split('.')[1],hvac_modes:['off','heat'],model:'Jasper',device_type:'Jasper'}
}]));
const registry=Object.keys(stores).map(entity_id=>({
  entity_id,unique_id:'uid-'+entity_id,platform:'resideo_native',disabled_by:null,device_id:entity_id.split('.')[1],
  config_entry_id:entity_id==='climate.other_account'?'account-b':'account-a'
}));
const devices=Object.fromEntries(registry.map(e=>[e.device_id,{id:e.device_id,model:'Jasper',manufacturer:'Resideo',identifiers:[['resideo_native',e.device_id]]}]));
window.__test.registry=registry;
const connection={async sendMessagePromise(req){
 if(req.type==='config/entity_registry/list')return [...registry,{entity_id:'climate.unrelated',platform:'other',disabled_by:null,config_entry_id:'account-a'}];
 window.__test.calls.push(structuredClone(req));const id=req.target.entity_id,store=stores[id];
 if(req.service.startsWith('set_')){
  if(window.__test.delayNextWrite){
   window.__test.delayNextWrite=false;
   await new Promise(resolve=>{window.__test.resumeWrite=resolve;});
  }
  if(window.__test.failNext){window.__test.failNext=false;throw new Error('Schedule changed; fetch it again before saving; no write was sent');}
  if(window.__test.unconfirmedNext){window.__test.unconfirmedNext=false;return {response:{[id]:{...structuredClone(store),status:'readback_unconfirmed',write_accepted:true,verification_status:'unconfirmed',mismatched_days:['Monday'],message:'Resideo accepted the write, but the requested result was not confirmed. Check the app and reload.'}}};}
  const data=req.service_data;if(data.expected_revision!==store.revision)throw new Error('Revision mismatch; no write was sent');
  if(req.service==='set_heating_schedule_enabled')store.schedule_enabled=data.enabled;
  else {
   const target=req.service==='set_heating_schedule_mode'?data.mode:'Timed';
   if(req.service==='set_heating_schedule_mode' && !data.confirm_change)throw new Error('Confirmation required');
   if(target==='Geofence'){store.geofence_settings={...store.geofence_settings,...data.geofence,has_sleep:Object.hasOwn(data.geofence,'sleep')?data.geofence.sleep!==null:!!store.geofence_settings?.has_sleep};store.days={};}
   else {const changes=Object.fromEntries(Object.entries(data.days).map(([day,periods])=>[day,periods.map(({source_time,...period})=>period)]));const days={...store.days,...changes};if(id.startsWith('climate.') && (!DAYS.slice(0,5).some(d=>days[d]?.length) || !DAYS.slice(5).some(d=>days[d]?.length)))throw new Error('Keep a weekday and weekend day');store.days=days;}
   if(states['switch.upstairs_geofencing'] && id==='climate.upstairs')states['switch.upstairs_geofencing'].state=target==='Geofence'?'on':'off';store.schedule_type=target;store.requires_conversion=target==='Geofence';store.requires_full_week=target==='Geofence';
  }
  store.revision='r'+window.__test.calls.length;
 }
 return {response:{[id]:structuredClone(store)}};
}};
const callApi=async(method,path,data)=>{
 window.__test.optionCalls.push({method,path,data:structuredClone(data)});
 if(method==='DELETE')return {type:'abort'};
 if(path.endsWith('/flow'))return {type:'form',flow_id:'options-test',step_id:'init',data_schema:Object.entries(window.__test.options).map(([name,value])=>({name,default:value}))};
 if(window.__test.failSidebarNext){window.__test.failSidebarNext=false;throw new Error('Settings unavailable');}
 window.__test.options={...data};sessionStorage.setItem('resideo-options',JSON.stringify(data));return {type:'create_entry'};
};
window.__hass={states,devices,connection,callApi};document.querySelector('${element}').hass=window.__hass;
</script></body></html>`;
const assetDir = fileURLToPath(new URL('../custom_components/resideo_native/www/', import.meta.url));
const scripts = new Map(fs.readdirSync(assetDir).filter(name => name.endsWith('.js')).flatMap(name => {
  const script = fs.readFileSync(assetDir + name, 'utf8');
  return [[name, script], [name.replace('.js', '-' + version + '.js'), script]];
}));
const server = http.createServer((req, res) => {
  const path = new URL(req.url, 'http://localhost').pathname;
  if (path === '/resideo_native/schedule-logo.png') {
    res.writeHead(200, {'Content-Type':'image/png'});
    res.end(fs.readFileSync(new URL('../custom_components/resideo_native/brand/logo.png',import.meta.url)));
    return;
  }
  if (path.startsWith('/resideo_native/')) {
    const script = scripts.get(path.slice('/resideo_native/'.length));
    res.writeHead(script ? 200 : 404, {'Content-Type': 'text/javascript'});
    res.end(script);
    return;
  }
  res.setHeader('Content-Type', 'text/html');
  res.end(html);
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
let browser,checks=0;const pass=label=>{checks++;console.log('PASS',label);};
try {
 browser=await chromium.launch({headless:true,...(process.env.RESIDEO_TEST_CHROMIUM?{executablePath:process.env.RESIDEO_TEST_CHROMIUM,args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu']}: {})});
 const root = 'http://127.0.0.1:' + server.address().port;
 const errors = [];
 const newPage = async (query='', width=1200) => {
   const page = await browser.newPage({viewport:{width,height:900}});
   page.setDefaultTimeout(5000);
   page.on('pageerror', e => errors.push(e.message));
   await page.goto(root+'/?'+query);
   return page;
 };
 const act = (scope, action) => scope.locator('[data-action="'+action+'"]');
 const control = (scope, name) => scope.locator('[data-control="'+name+'"]');
 const card = (scope, id) => scope.locator('[data-open="'+id+'"]');
 const week = (scope, action) => scope.locator('[data-week-action="'+action+'"]');
 const writeCalls = page => page.evaluate(()=>window.__test.calls.filter(c=>c.service.startsWith('set_')));
 const lastWrite = async page => (await writeCalls(page)).at(-1);
 const routine = (page,id) => page.evaluate(id=>structuredClone(window.__test.stores[id]),id);
 const save = async scope => {
   await act(scope,'save').click();
   await scope.getByText('Saved to Resideo and read back successfully.',{exact:false}).waitFor();
 };
 const ready = scope => week(scope,'edit').first().waitFor();
 const dialog = scope => scope.locator('dialog[open]').last();
 const edit = async (scope,index=0) => {
   await week(scope,'edit').nth(index).click();
   return dialog(scope);
 };
 const editTemperature = async (scope,value,index=0) => {
   const form = await edit(scope,index);
   await form.getByLabel(/temperature/i).fill(String(value));
   await form.locator('[data-apply]').click();
 };
 const setStart = async (scope,time) => {
   const [hour,minute] = time.split(':');
   await scope.getByLabel('Start hour',{exact:true}).selectOption(hour);
   await scope.getByLabel('Start minute',{exact:true}).selectOption(minute);
 };
 const editTime = async (scope,time) => {
   const form = await edit(scope);
   await setStart(form,time);
   await form.locator('[data-apply]').click();
 };
 const removeFirst = async scope => {
   const form = await edit(scope);
   await form.locator('[data-remove]').click();
 };
 const day = (scope,name) => scope.locator('[data-day="'+name+'"]');
 const goBack = scope => act(scope,'back').click();
 const discard = async scope => {
   await act(scope,'discard').first().click();
   await scope.locator('dialog[open] [data-leave]').click();
 };
 const expectNoOverflow = async page => assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 const page = await newPage('config_entry=account-a');
 const upstairs='climate.upstairs', dhw='water_heater.hot_water';
 await card(page,upstairs).waitFor();
 assert.equal(await page.locator('[data-open]').count(),3);
 assert.equal(await card(page,'climate.other_account').count(),0);
 assert.equal(await card(page,'climate.unrelated').count(),0);
 assert.equal(await page.evaluate(()=>window.__test.calls.length),0);
 pass('picker discovers eligible devices in the selected account without fetching schedules');
 const pickerState=async (state,temp)=>page.evaluate(({element,id,state,temp})=>{
   const editor=document.querySelector(element),h=window.__hass,old=h.states[id];
   editor.hass={...h,states:{...h.states,[id]:{...old,state,attributes:{...old.attributes,current_temperature:temp}}}};
 },{element,id:upstairs,state,temp});
 await pickerState('unavailable',null);
 assert.ok(await card(page,upstairs).isDisabled());
 await pickerState('heat',21.5);
 assert.ok(await card(page,upstairs).isEnabled());
 assert.equal(await card(page,upstairs).locator('.digits').innerText(),'21.5°');
 await pickerState('heat',22);
 assert.equal(await card(page,upstairs).locator('.digits').innerText(),'22°');
 await page.evaluate(element=>document.querySelector(element).hass=window.__hass,element);
 assert.equal(await page.evaluate(()=>window.__test.calls.length),0);
 pass('picker follows offline, recovery and temperature updates without a schedule request');
 await page.getByText('Show entity IDs',{exact:true}).click();
 assert.ok(await card(page,upstairs).getByText(upstairs,{exact:true}).isVisible());
 await page.getByText('Show entity IDs',{exact:true}).click();
 await act(page,'entities').click();
 assert.equal((await writeCalls(page)).length,0);
 pass('device IDs and registry refresh are local read-only actions');
 const columns = scope => scope.locator('.cards').evaluate(grid=>getComputedStyle(grid).gridTemplateColumns.split(' ').length);
 assert.equal(await columns(page),2);
 assert.equal(await page.locator('.card.heat .thermo').count(),2);
 assert.equal(await page.locator('.card.dhw .tank').count(),1);
 await page.screenshot({path:screenshots+'/picker-desktop.png',fullPage:true});
 await page.setViewportSize({width:320,height:740});
 assert.equal(await columns(page),1);
 await expectNoOverflow(page);
 await page.screenshot({path:screenshots+'/picker-narrow.png',fullPage:true});
 await page.setViewportSize({width:1200,height:900});
 pass('illustrated cards switch from a desktop grid to a single column at phone width');
 assert.equal(await page.evaluate(()=>customElements.get('resideo-schedule-panel').name),'PreviousSchedulePanel');
 pass('versioned component runs alongside a previously registered panel');
 await card(page,upstairs).click();
 await ready(page);
 assert.equal((await writeCalls(page)).length,0);
 assert.equal(await page.getByRole('button',{name:'Full schedule editor'}).count(),0);
 pass('device card opens the unified editor without writing');
 await page.getByRole('heading',{name:'Daily overview'}).waitFor();
 assert.equal(await page.locator('dt').filter({hasText:'At midnight'}).locator('..').locator('dd').innerText(),'16 °C');
 pass('daily overview starts at the last Sunday setpoint on Monday morning');
 await page.screenshot({path:screenshots+'/schedule-controls-desktop.png',fullPage:true});
 const form = await edit(page);
 const temperature=form.getByLabel(/temperature/i);
 await temperature.fill('19.5');
 assert.ok(await temperature.evaluate(el=>el===el.getRootNode().activeElement));
 await form.locator('[data-apply]').click();
 pass('separate period dialog retains keyboard focus while entering a temperature');
 assert.ok(await control(page,'settings').isDisabled());
 pass('an unsaved draft protects against a remount from account settings');
 await act(page,'review').click();
 assert.equal((await writeCalls(page)).length,0);
 await save(page);
 let sent=await lastWrite(page);
 assert.equal(sent.target.entity_id,upstairs);
 assert.equal(sent.service_data.expected_revision,'r0');
 assert.deepEqual(Object.keys(sent.service_data.days),['Monday']);
 assert.equal(sent.service_data.days.Monday[0].temperature,19.5);
 assert.deepEqual((await routine(page,upstairs)).days.Tuesday,[]);
 pass('review is read only; apply targets just the edited day, device and loaded revision');
 await page.evaluate(id=>{const s=window.__test.stores[id];s.days.Monday[0].temperature=19;s.revision='other-app';},upstairs);
 await act(page,'load').click();
 const refreshed=await edit(page);
 assert.equal(await refreshed.getByLabel(/temperature/i).inputValue(),'19');
 await refreshed.locator('[data-close]').click();
 pass('explicit Reload reads app-side changes');
 await removeFirst(page);
 await act(page,'review').click();await save(page);
 assert.equal((await lastWrite(page)).service_data.days.Monday.length,1);
 pass('deleting one period keeps the other period');
 await page.evaluate(id=>{
   const s=window.__test.stores[id];
   for(const name of Object.keys(s.days))s.days[name]=['Monday','Thursday','Sunday'].includes(name)?[{time:'08:00',temperature:16}]:[];
   s.revision='sparse';
 },upstairs);
 await act(page,'load').click();
 await removeFirst(page);await act(page,'review').click();
 await page.getByText('All periods on Monday will be removed.',{exact:false}).waitFor();
 await act(page,'close-review').click();
 assert.equal(await week(page,'edit').count(),0);
 await act(page,'review').click();await save(page);
 assert.deepEqual((await lastWrite(page)).service_data.days,{Monday:[]});
 pass('clear-day review warns, returns to draft and preserves all other days');
 for(const name of ['Thursday','Sunday']){
   await day(page,name).click();await removeFirst(page);
   const writes=(await writeCalls(page)).length;
   await act(page,'review').click();
   await page.getByText(/Keep at least one weekday/).first().waitFor();
   assert.equal((await writeCalls(page)).length,writes);
   await discard(page);
   pass('emptying the last '+(name==='Thursday'?'weekday':'weekend day')+' is blocked');
 }
 await day(page,'Monday').click();
 const backupDays=(await routine(page,upstairs)).days;
 await control(page,'status').click();
 await page.getByText('Turn this thermostat’s native schedule Off.',{exact:false}).waitFor();
 await save(page);
 sent=await lastWrite(page);
 assert.equal(sent.service,'set_heating_schedule_enabled');
 assert.equal(sent.service_data.enabled,false);
 assert.equal(sent.service_data.days,undefined);
 assert.deepEqual((await routine(page,upstairs)).days,backupDays);
 pass('native pause is a status-only reviewed write and preserves the routine');
 await control(page,'status').click();await save(page);
 assert.equal((await lastWrite(page)).service_data.enabled,true);
 pass('native resume verifies the schedule enabled state');
 await control(page,'backup').click();
 const transfer=page.waitForEvent('download');await act(page,'export').click();
 const backup=JSON.parse(fs.readFileSync(await (await transfer).path(),'utf8'));
 assert.equal(backup.format,'resideo-native-schedule-v1');
 assert.equal(backup.days.Sunday.length,1);
 await goBack(page);
 pass('a confirmed schedule exports in the production backup format');
 await control(page,'geofence').click();
 assert.equal(await page.getByLabel('Home geofence temperature',{exact:true}).inputValue(),'');
 const oldWrites=(await writeCalls(page)).length;
 await page.getByLabel('Home geofence temperature',{exact:true}).fill('20');
 await page.getByLabel('Away geofence temperature',{exact:true}).fill('16');
 await act(page,'review').click();
 assert.equal((await writeCalls(page)).length,oldWrites);
 assert.ok(await act(page,'save').isDisabled());
 await page.locator('#confirm-conversion').check();await save(page);
 sent=await lastWrite(page);
 assert.equal(sent.target.entity_id,upstairs);
 assert.deepEqual(sent.service_data.geofence,{home_temperature:20,away_temperature:16});
 pass('Geofence starts without guessed temperatures and requires explicit conversion consent');
 await control(page,'timed').waitFor();
 await control(page,'backup').click();
 const beforeImport=(await writeCalls(page)).length;
 const incompleteBackup=structuredClone(backup);
 delete incompleteBackup.days.Sunday;
 await page.locator('#file').setInputFiles({name:'incomplete.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(incompleteBackup))});
 await page.getByText('Backup must include all seven days. Use an empty list for a day without periods.',{exact:true}).waitFor({state:'visible'});
 assert.equal((await writeCalls(page)).length,beforeImport);
 assert.ok(await act(page,'import').isVisible());
 pass('missing Sunday is rejected without writing and the backup importer remains available');
 await page.locator('#file').setInputFiles({name:'backup.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(backup))});
 await page.getByText('Backup imported into draft only.',{exact:false}).waitFor();
 assert.equal((await writeCalls(page)).length,beforeImport);
 await act(page,'review').click();
 assert.equal(await page.locator('.reviewday').count(),7);
 assert.match(await page.locator('[data-retained-settings]').innerText(),/will not carry over fan or room priority/);
 await page.locator('#confirm-conversion').check();await save(page);
 assert.deepEqual((await routine(page,upstairs)).days,backup.days);
 pass('imported backup restores through explicit full-week conversion');
 await control(page,'settings').click();
 await page.getByLabel('Refresh interval',{exact:true}).fill('120');
 await page.locator('[data-option=show_schedule_sidebar]').check();
 const beforeSettings=(await writeCalls(page)).length;
 await act(page,'settings-save').click();
 await page.getByText('Integration settings saved.',{exact:false}).waitFor();
 assert.equal((await writeCalls(page)).length,beforeSettings);
 assert.deepEqual(await page.evaluate(()=>window.__test.options),{poll_interval:120,default_hold:'TemporaryHold',show_schedule_sidebar:true});
 pass('account options use the HA options flow without thermostat commands');
 await act(page,'settings').click();
 assert.ok(await page.locator('[data-option=show_schedule_sidebar]').isChecked());
 await act(page,'settings-cancel').click();
 assert.equal((await page.evaluate(()=>window.__test.optionCalls)).at(-1).method,'DELETE');
 pass('saved sidebar preference reopens and cancelling closes the options flow');
 const sidebar=page.getByRole('switch',{name:'Add scheduler to sidebar',exact:true});
 await sidebar.click();
 await page.getByText('Sidebar shortcut disabled for this account.',{exact:false}).waitFor();
 assert.equal(await sidebar.getAttribute('aria-checked'),'false');
 assert.equal((await writeCalls(page)).length,beforeSettings);
 pass('standalone sidebar switch updates only this account preference');
 await page.evaluate(()=>{window.__test.failSidebarNext=true;});await sidebar.click();
 await page.getByText('Could not change the sidebar setting: Settings unavailable',{exact:true}).waitFor();
 assert.equal(await sidebar.getAttribute('aria-checked'),'false');
 assert.equal((await page.evaluate(()=>window.__test.optionCalls)).at(-1).method,'DELETE');
 pass('failed sidebar save closes its options flow and keeps the last reported state');
 await goBack(page);
 await goBack(page);
 await card(page,dhw).click();await ready(page);
 assert.equal(await control(page,'geofence').count(),0);
 assert.equal(await control(page,'status').count(),0);
 pass('hot-water zones show their own controls');
 await editTime(page,'07:10');
 await act(page,'review').click();await save(page);
 sent=await lastWrite(page);
 assert.equal(sent.service,'set_hot_water_schedule');
 assert.equal(sent.service_data.days.Monday.length,4);
 assert.equal(sent.service_data.days.Monday[1].time,'08:00');
 pass('DHW time edits retain the other transitions');
 await removeFirst(page);await removeFirst(page);
 await act(page,'review').click();await save(page);
 assert.deepEqual((await lastWrite(page)).service_data.days,{Monday:[]});
 pass('removing paired windows can clear a DHW day');
 await day(page,'Sunday').click();await week(page,'add').click();
 const windowForm=dialog(page);
 await setStart(windowForm,'22:00');
 await windowForm.getByLabel('End hour',{exact:true}).selectOption('01');
 await windowForm.getByLabel('End minute',{exact:true}).selectOption('00');
 await windowForm.locator('[data-apply]').click();
 await act(page,'review').click();await save(page);
 const paired=(await lastWrite(page)).service_data.days;
 assert.equal(paired.Sunday.at(-1).state,'On');
 assert.equal(paired.Monday[0].state,'Off');
 assert.deepEqual(Object.keys(paired).sort(),['Monday','Sunday']);
 pass('adding an overnight hot-water window reviews both dates and wraps Sunday into Monday');
 // Native periods can be returned in insertion order. Removing the 08:00
 // end must remove the 06:00 start, never the evening start at 18:00.
 const unordered = await newPage('config_entry=account-a');
 await unordered.evaluate(id=>{
   const rows = [
     {time:'08:00:00',state:'Off'}, {time:'06:00:00',state:'On'},
     {time:'20:00:00',state:'Off'}, {time:'18:00:00',state:'On'}
   ];
   window.__test.stores[id].days.Monday=structuredClone(rows);
   window.__test.stores[id].days.Tuesday=structuredClone(rows);
 },dhw);
 const untouchedTuesday=(await routine(unordered,dhw)).days.Tuesday;
 await card(unordered,dhw).click();await ready(unordered);
 assert.deepEqual(await unordered.locator('.rw-row time').allTextContents(),['06:00','08:00','18:00','20:00']);
 assert.equal(await unordered.locator('.rw-metric dd').first().textContent(),'4 h');
 await day(unordered,'Tuesday').click();
 assert.equal(await unordered.locator('.rw-metric dd').last().textContent(),'Off');
 await day(unordered,'Monday').click();
 await unordered.getByRole('button',{name:'Edit 08:00 transition',exact:true}).click();
 await dialog(unordered).getByText(/Paired with Monday at 06:00/).waitFor();
 await dialog(unordered).locator('[data-remove]').click();
 assert.deepEqual(await unordered.locator('.rw-row time').allTextContents(),['18:00','20:00']);
 await act(unordered,'review').click();await save(unordered);
 assert.deepEqual((await lastWrite(unordered)).service_data.days,
   {Monday:[{time:'18:00',state:'On'},{time:'20:00',state:'Off'}]});
 assert.deepEqual((await routine(unordered,dhw)).days.Tuesday,untouchedTuesday);
 await unordered.close();
 pass('unordered native DHW periods display chronologically and removing a morning pair retains the evening and every untouched day');

 await day(page,'Tuesday').click();await editTime(page,'07:10');
 await page.evaluate(()=>{window.__test.failNext=true;});
 await act(page,'review').click();
 const conflictCount=(await writeCalls(page)).length;
 await act(page,'save').click();
 await page.getByText(/Schedule changed; fetch it again before saving/).waitFor();
 assert.equal((await writeCalls(page)).length,conflictCount+1);
 assert.equal(await (await edit(page)).getByLabel('Start minute',{exact:true}).inputValue(),'10');
 await dialog(page).locator('[data-close]').click();await discard(page);
 pass('stale revision is reported without replay or draft loss');
 await editTime(page,'07:10');
 await page.evaluate(()=>{window.__test.unconfirmedNext=true;});
 await act(page,'review').click();
 const unconfirmedCount=(await writeCalls(page)).length;
 await act(page,'save').click();
 await page.getByText(/last write|accepted the write|accepted but unconfirmed/i).first().waitFor();
 assert.equal((await writeCalls(page)).length,unconfirmedCount+1);
 assert.ok(await act(page,'review').isDisabled());
 await discard(page);
 pass('accepted but unconfirmed write requires reload before another save');
 await page.setViewportSize({width:390,height:844});await expectNoOverflow(page);
 await page.screenshot({path:screenshots+'/editor-mobile.png',fullPage:true});
 pass('daily view fits a phone viewport');
 const other=await newPage('config_entry=account-b');
 await card(other,'climate.other_account').waitFor();
 assert.equal(await other.locator('[data-open]').count(),1);
 assert.equal(await other.evaluate(()=>window.__test.calls.length),0);
 await card(other,'climate.other_account').click();await ready(other);
 await control(other,'settings').click();
 await other.getByLabel('Refresh interval',{exact:true}).waitFor();
 assert.ok((await other.evaluate(()=>window.__test.optionCalls.filter(c=>c.method==='POST' && c.path.endsWith('/flow')))).every(c=>c.data.handler==='account-b'));
 await other.close();
 pass('a one-device account shows its card and opens its own account settings');
 const entry=await newPage('config_entry=account-a');
 await card(entry,upstairs).waitFor();
 await entry.evaluate(()=>{
   const host=document.createElement('home-assistant');host.hass={states:{'sensor.upstairs_schedule_editor':{attributes:{resideo_schedule_editor:true,editor_url:'/resideo-schedules?config_entry=account-a&entity=climate.upstairs'}}}};document.body.append(host);
   const button=document.createElement('button');button.textContent='Schedule editor entity';button.addEventListener('click',()=>button.dispatchEvent(new CustomEvent('hass-more-info',{bubbles:true,composed:true,detail:{entityId:'sensor.upstairs_schedule_editor'}})));host.append(button);
   window.unrelatedMoreInfoSeen=false;window.addEventListener('hass-more-info',()=>{window.unrelatedMoreInfoSeen=true;});host.dispatchEvent(new CustomEvent('hass-more-info',{bubbles:true,composed:true,detail:{entityId:'sensor.unrelated'}}));
 });
 assert.equal(await entry.evaluate(()=>window.unrelatedMoreInfoSeen),true);pass('entity navigation leaves unrelated more-info events untouched');
 await entry.getByRole('button',{name:'Schedule editor entity',exact:true}).click();
 await entry.waitForURL('**/resideo-schedules?config_entry=account-a&entity=climate.upstairs');
 await ready(entry);
 assert.equal((await writeCalls(entry)).length,0);
 pass('device schedule entity opens the unified editor directly');
 await entry.close();

 const special=await newPage('config_entry=account-a&entity='+upstairs);
 await ready(special);
 await special.evaluate(id=>{
   const s=window.__test.stores[id];s.native_schema={schedule_subtype:'NA'};s.write_supported=false;s.schedule_controls_supported=false;
 },upstairs);
 await act(special,'load').click();
 await special.getByText(/read.only|not supported for editing/i).first().waitFor();
 assert.equal(await week(special,'add').count(),0);
 assert.equal(await special.locator('[data-action=review]:visible').count(),0);
 pass('read-only routine cannot be edited or reviewed for writing');
 await special.evaluate(id=>{
   Object.assign(window.__test.stores[id],{schedule_type:'None',native_schema:{schedule_subtype:'EMEA'},write_supported:true,schedule_controls_supported:true,schedule_enabled:false,requires_full_week:true,days:{}});
 },upstairs);
 await act(special,'load').click();
 await control(special,'create').waitFor();
 await control(special,'status').click();
 await save(special);
 assert.equal((await lastWrite(special)).service_data.days,undefined);
 pass('a disabled routine resumes without replacing or creating periods');
 await control(special,'create').click();
 await act(special,'add').waitFor();
 assert.equal((await writeCalls(special)).length,1);
 pass('empty device offers direct Create without a full-editor detour or a write');
 await special.close();

 const geoEntry=await newPage('config_entry=account-a&entity='+upstairs+'&mode=Geofence');
 await geoEntry.getByLabel('Home geofence temperature',{exact:true}).waitFor();
 assert.equal(await geoEntry.getByLabel('Home geofence temperature',{exact:true}).inputValue(),'');
 assert.equal((await writeCalls(geoEntry)).length,0);
 await geoEntry.close();
 pass('mode-specific entity links open the requested profile without a write');
 const modePage=await newPage('config_entry=account-a');
 await card(modePage,upstairs).waitFor();
 await modePage.evaluate(()=>{
   const id='switch.upstairs_geofencing';window.__hass.states[id]={state:'off',attributes:{resideo_schedule_mode:true,editor_url:'/resideo-schedules?config_entry=account-a&entity=climate.upstairs'}};
   const row=document.createElement('hui-toggle-entity-row'),generic=document.createElement('hui-generic-entity-row');generic.config={entity:id};generic.hass=window.__hass;
   const toggle=document.createElement('ha-switch'),button=document.createElement('button');button.textContent='Geofencing left/right switch';button.setAttribute('role','switch');button.setAttribute('aria-checked','false');toggle.checked=false;toggle.attachShadow({mode:'open'}).append(button);toggle.addEventListener('click',()=>sessionStorage.setItem('unexpected-mode-service','true'));
   generic.append(toggle);row.attachShadow({mode:'open'}).append(generic);document.body.prepend(row);
 });
 const modeToggle=modePage.getByRole('switch',{name:'Geofencing left/right switch',exact:true});const currentMode=()=>modePage.evaluate(()=>window.__hass.states['switch.upstairs_geofencing'].state);const modeWrites=()=>modePage.evaluate(()=>window.__test.calls.filter(c=>c.service.startsWith('set_')));
 const originalURL=modePage.url();
 await modeToggle.click();
 let popup=modePage.locator('dialog.resideo-mode-popup');
 await popup.getByLabel('Home geofence temperature',{exact:true}).fill('21');
 assert.equal(modePage.url(),originalURL);
 assert.equal(await currentMode(),'off');
 assert.equal((await modeWrites()).length,0);
 await popup.getByRole('button',{name:'Cancel',exact:true}).click();
 const closePrompt=modePage.getByRole('button',{name:'Discard and return',exact:true});
 await modePage.getByRole('button',{name:/keep editing/i}).click();
 assert.equal(await popup.getByLabel('Home geofence temperature',{exact:true}).inputValue(),'21');
 await modePage.keyboard.press('Escape');
 await closePrompt.click();
 await popup.waitFor({state:'detached'});
 assert.equal(await currentMode(),'off');
 pass('Cancel and Escape guard dirty popup drafts; closing leaves observed state unchanged');
 await modeToggle.click();popup=modePage.locator('dialog.resideo-mode-popup');await popup.getByLabel('Home geofence temperature',{exact:true}).waitFor();assert.equal(await popup.getByLabel('Home geofence temperature',{exact:true}).inputValue(),'');await popup.getByLabel('Home geofence temperature',{exact:true}).fill('20');await popup.getByLabel('Away geofence temperature',{exact:true}).fill('16');await popup.getByRole('button',{name:'Create Sleep Settings',exact:true}).click();await setTime(popup.getByRole('group',{name:'Sleep start',exact:true}),'22:00');await setTime(popup.getByRole('group',{name:'Sleep end',exact:true}),'06:00');await popup.getByLabel('Night temperature',{exact:true}).fill('16.5');await popup.getByRole('button',{name:'Save sleep settings',exact:true}).click();assert.equal((await modeWrites()).length,0);await modePage.screenshot({path:screenshots+'/mode-on-setup.png',fullPage:true});await popup.locator('[data-action=review]').click();await popup.getByText('Sleep: 22:00 → 06:00, 16.5°.',{exact:false}).waitFor();assert.equal((await modeWrites()).length,0);assert.ok(await popup.locator('[data-action=save]').isDisabled());await modePage.screenshot({path:screenshots+'/mode-on-review.png',fullPage:true});await popup.locator('#confirm-conversion').check();
 await modePage.evaluate(()=>{window.__test.delayNextWrite=true;});
 await popup.locator('[data-action=save]').click();
 await modePage.waitForFunction(()=>typeof window.__test.resumeWrite==='function');
 await popup.getByRole('button',{name:'Cancel',exact:true}).click();
 await modePage.keyboard.press('Escape');
 assert.ok(await popup.isVisible());
 assert.equal(await modePage.getByRole('dialog',{name:'Discard setup changes?'}).count(),0);
 await modePage.evaluate(()=>window.__test.resumeWrite());
 await popup.waitFor({state:'detached'});
 pass('pending mode writes cannot be closed prematurely by Cancel or Escape');assert.equal(await currentMode(),'on');let modeSent=(await modeWrites()).at(-1);assert.equal(modeSent.service_data.mode,'Geofence');assert.deepEqual(modeSent.service_data.geofence.sleep,{start_time:'22:00',end_time:'06:00',temperature:16.5});assert.equal(await modePage.evaluate(()=>sessionStorage.getItem('unexpected-mode-service')),null);pass('On popup creates overnight sleep locally, reviews it, then saves once and closes with observed Geofence On');
 await modeToggle.click();popup=modePage.locator('dialog.resideo-mode-popup');
 await act(popup,'add').waitFor();
 assert.equal(await popup.getByLabel('Home geofence temperature',{exact:true}).count(),0);
 assert.equal((await modeWrites()).length,1);
 pass('Geofencing Off starts the Timed editor and sends no premature write');
 await act(popup,'add').click();
 await setTime(popup.locator('.time-pick'),'07:00');
 await popup.locator('[data-field=temperature]').fill('19');
 await popup.locator('[data-copy=Saturday]').check();await act(popup,'copy').click();
 await act(popup,'review').click();
 assert.equal(await popup.locator('.reviewday').count(),7);
 await popup.locator('#confirm-conversion').check();await act(popup,'save').click();
 await popup.waitFor({state:'detached'});
 assert.equal(await currentMode(),'off');
 const timedWrite=(await modeWrites()).at(-1);
 assert.equal(timedWrite.service_data.mode,'Timed');
 assert.equal(Object.keys(timedWrite.service_data.days).length,7);
 assert.deepEqual(timedWrite.service_data.days.Tuesday,[]);
 pass('Timed popup saves one explicitly confirmed full-week request and closes');
 await card(modePage,upstairs).click();await ready(modePage);
 await control(modePage,'geofence').click();
 await act(modePage,'sleep-edit').click();
 const sleepMinutes=modePage.getByRole('group',{name:'Sleep start',exact:true}).locator('[data-part=m] option');
 assert.deepEqual(await sleepMinutes.evaluateAll(options=>options.map(option=>option.value)),['','00','15','30','45']);
 await modePage.getByLabel('Night temperature',{exact:true}).fill('17');
 await act(modePage,'sleep-save').click();await act(modePage,'review').click();
 await modePage.locator('#confirm-conversion').check();await save(modePage);
 assert.equal((await lastWrite(modePage)).service_data.geofence.sleep.temperature,17);
 pass('Geofence settings preserve edited overnight Sleep temperature');
 await control(modePage,'geofence').click();
 await modePage.getByLabel('Home geofence temperature',{exact:true}).fill('21');
 await act(modePage,'review').click();await save(modePage);
 assert.equal(Object.hasOwn((await lastWrite(modePage)).service_data.geofence,'sleep'),false);
 pass('a Home-only change omits Sleep so the native sleep rule survives');
 await control(modePage,'geofence').click();await act(modePage,'sleep-remove').click();
 await act(modePage,'review').click();
 assert.equal(await modePage.locator('#confirm-conversion').count(),0);
 await save(modePage);
 assert.equal((await lastWrite(modePage)).service_data.geofence.sleep,null);
 pass('removing Sleep explicitly preserves the current Geofence mode');
 await modePage.setViewportSize({width:320,height:740});
 await modeToggle.click();popup=modePage.locator('dialog.resideo-mode-popup');
 await act(popup,'add').click();
 const timeGroup=popup.getByRole('group',{name:'Period 1 start time',exact:true});
 const offeredMinutes=await timeGroup.locator('[data-part=m] option').evaluateAll(options=>options.map(option=>option.value));
 assert.deepEqual(offeredMinutes,['','00','15','30','45']);
 await setTime(timeGroup,'18:45');
 assert.equal(await timeOf(timeGroup),'18:45');
 const widths=await timeGroup.locator('select').evaluateAll(selects=>selects.map(select=>select.getBoundingClientRect().width));
 assert.equal(widths.length,2);
 assert.ok(widths.every(width=>width>=52),'Narrow popup must fit the hour, minute and arrows');
 assert.ok(await popup.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
 await expectNoOverflow(modePage);
 await modePage.screenshot({path:screenshots+'/mode-popup-320px.png',fullPage:true});
 pass('populated hour/minute selectors and timed popup fit at 320px');
 await modePage.close();
 const pinnedPage=await newPage('config_entry=account-a');
 await card(pinnedPage,upstairs).waitFor();
 await pinnedPage.evaluate(id=>{
   const card=document.createElement('resideo-schedule-card');
   card.setConfig({entity:id,config_entry:'account-a',title:'Pinned thermostat'});
   card.hass=window.__hass;
   document.body.append(card);
 },upstairs);
 const pinned=pinnedPage.locator('resideo-schedule-card');
 await ready(pinned);
 assert.equal(await pinned.locator('[data-open]').count(),0);
 assert.equal((await writeCalls(pinnedPage)).length,0);
 pass('pinned Lovelace card opens the configured device and account through its normal API');
 await editTemperature(pinned,20);
 await act(pinned,'review').click();
 await pinnedPage.evaluate(id=>{
   const old=window.__test.registry.find(row=>row.entity_id===id);
   old.unique_id='new-thermostat';old.device_id='replacement-device';
 },upstairs);
 await act(pinned,'save').click();
 await pinned.locator('[role=status]').filter({hasText:/changed|replaced|unavailable|reload|different/i}).waitFor();
 assert.equal((await writeCalls(pinnedPage)).length,0);
 pass('reassigning the same HA entity ID while reviewing a draft never writes to the replacement device');
 await pinnedPage.close();

 const copyPage=await newPage('config_entry=account-a');
 await card(copyPage,upstairs).waitFor();
 await copyPage.evaluate(id=>window.__test.stores[id].days.Saturday.reverse(),upstairs);
 await card(copyPage,upstairs).click();
 await ready(copyPage);
 await week(copyPage,'copy').click();
 const copyForm=dialog(copyPage);
 await copyForm.locator('[data-preset=weekend]').click();
 assert.deepEqual(await copyForm.locator('[name=target]:checked').evaluateAll(nodes=>nodes.map(n=>n.value)),['Saturday','Sunday']);
 await copyForm.locator('[name=target][value=Tuesday]').check();
 await copyForm.locator('[data-apply]').click();
 await act(copyPage,'review').click();await save(copyPage);
 assert.deepEqual(Object.keys((await lastWrite(copyPage)).service_data.days),['Tuesday']);
 pass('copy skips an identical unordered target while updating changed days');
 await copyPage.close();

 const emptyWater=await newPage('config_entry=account-a&entity='+dhw);
 await ready(emptyWater);
 await emptyWater.evaluate(id=>Object.assign(window.__test.stores[id],{revision:'empty',days:{},requires_full_week:true}),dhw);
 await act(emptyWater,'load').click();await control(emptyWater,'create').click();
 for (const [weekday,time,state] of [['Sunday','23:00','On'],['Monday','01:00','Off']]) {
   await day(emptyWater,weekday).click();await act(emptyWater,'add').click();
   await setTime(emptyWater.locator('.time-pick'),time);
   await emptyWater.locator('[data-field=state]').selectOption(state);
 }
 await act(emptyWater,'review').click();await save(emptyWater);
 const splitWeek=(await lastWrite(emptyWater)).service_data.days;
 assert.equal(Object.keys(splitWeek).length,7);
 assert.deepEqual(splitWeek.Sunday.map(p=>[p.time,p.state]),[['23:00','On']]);
 assert.deepEqual(splitWeek.Monday.map(p=>[p.time,p.state]),[['01:00','Off']]);
 assert.deepEqual(splitWeek.Tuesday,[]);
 pass('blank DHW creation accepts one native overnight window and five empty days');
 await emptyWater.close();

 for(const scenario of ['unchanged','changed','reassigned during read','read failed']){
   const recovery=await newPage('config_entry=account-a&entity='+upstairs);
   await ready(recovery);await editTemperature(recovery,24);
   await act(recovery,'review').click();
   await recovery.evaluate(id=>{window.__hass.states[id].state='unavailable';},upstairs);
   await act(recovery,'save').click();
   await act(recovery,'entities').waitFor();
   assert.equal((await writeCalls(recovery)).length,0);
   await recovery.evaluate(({id,scenario})=>{
     window.__hass.states[id].state='heat';
     if(scenario==='changed')window.__test.stores[id].revision='updated-elsewhere';
     const connection=window.__hass.connection,send=connection.sendMessagePromise;
     connection.sendMessagePromise=async req=>{
       const result=await send(req);
       if(req.service==='get_heating_schedule'){
         connection.sendMessagePromise=send;
         if(scenario==='reassigned during read')window.__test.registry.find(row=>row.entity_id===id).unique_id='replacement';
         if(scenario==='read failed')throw new Error('Temporary read failure');
       }
       return result;
     };
   },{id:upstairs,scenario});
   await act(recovery,'entities').click();
   if(scenario==='reassigned during read'){
     await recovery.getByText(/Could not confirm the device/).waitFor();
     assert.equal(await act(recovery,'review').count(),0);
   }else if(scenario==='changed'){
     await recovery.getByText(/cloud schedule changed or is no longer editable/).waitFor();
     assert.ok(await act(recovery,'review').isDisabled());
   }else{
     if(scenario==='read failed'){
       await recovery.getByText(/Temporary read failure/).waitFor();
       await act(recovery,'entities').click();
     }
     await recovery.getByText(/Device and cloud revision confirmed/).waitFor();
     assert.equal((await writeCalls(recovery)).length,0);
     assert.equal(await act(recovery,'save').count(),0);
     await act(recovery,'review').click();await save(recovery);
     const data=(await lastWrite(recovery)).service_data;
     assert.equal(data.expected_revision,'r0');assert.equal(data.days.Monday[0].temperature,24);
   }
   assert.equal((await writeCalls(recovery)).length,['unchanged','read failed'].includes(scenario)?1:0);
   await recovery.close();
 }
 pass('unsent drafts require matching ownership and revision, survive temporary read failure and never save automatically');

 const legacy=await newPage('config_entry=account-a');
 await card(legacy,upstairs).waitFor();
 await legacy.evaluate(id=>{const rows=window.__test.stores[id].days.Monday;rows[0].time='07:07:00';rows.reverse();},upstairs);
 await card(legacy,upstairs).click();await control(legacy,'backup').click();
 const legacyDownload=legacy.waitForEvent('download');await act(legacy,'export').click();
 const legacyFile=fs.readFileSync(await (await legacyDownload).path());
 await goBack(legacy);
 await legacy.evaluate(id=>Object.assign(window.__test.stores[id],{
   revision:'after-switch',schedule_type:'Geofence',requires_conversion:true,requires_full_week:true,
   geofence_settings:{home_temperature:20,away_temperature:16}
 }),upstairs);
 await act(legacy,'load').click();await control(legacy,'timed').waitFor();await control(legacy,'backup').click();
 await legacy.locator('#file').setInputFiles({name:'backup.json',mimeType:'application/json',buffer:legacyFile});
 await act(legacy,'review').click();
 assert.match(await legacy.locator('[data-retained-settings]').innerText(),/will not carry over/);
 assert.equal((await writeCalls(legacy)).length,0);
 await legacy.locator('#confirm-conversion').check();await save(legacy);
 assert.deepEqual((await lastWrite(legacy)).service_data.days.Monday[0],{time:'07:07',temperature:19});
 await legacy.close();
 pass('exported legacy clocks survive Geofence backup import and explicit review without claiming native settings');

 const restore=await newPage('config_entry=account-a');
 await card(restore,upstairs).waitFor();
 await restore.evaluate(id=>Object.assign(window.__test.stores[id],{
   schedule_type:'Geofence',requires_conversion:true,requires_full_week:true,
   geofence_settings:{home_temperature:20,away_temperature:16,has_sleep:false}
 }),upstairs);
 await restore.evaluate(id=>{
   const days=window.__test.stores[id].days;
   days.Monday[0].temperature=21.111111;
   days.Wednesday[0].temperature=21.111111;days.Wednesday.reverse();
   days.Thursday[0].temperature=21;
 },upstairs);
 await card(restore,upstairs).click();
 await control(restore,'timed').click();
 await restore.locator('[data-copy=Wednesday]').check();await act(restore,'copy').click();
 assert.equal(await restore.locator(element).evaluate(el=>el.hasPopupEdits),false);
 await restore.locator('[data-copy=Thursday]').check();await act(restore,'copy').click();
 assert.equal(await restore.locator(element).evaluate(el=>el.hasPopupEdits),true);
 await setTime(restore.locator('.period-row').first().locator('.time-pick'),'08:15');
 await act(restore,'review').click();
 assert.match(await restore.locator('[data-retained-settings]').innerText(),/Monday 08:15, 22:00/);
 await restore.locator('#confirm-conversion').check();
 await restore.evaluate(id=>{window.__hass.states[id].state='unavailable';},upstairs);
 await act(restore,'save').click();await act(restore,'entities').waitFor();
 await restore.evaluate(id=>{window.__hass.states[id].state='heat';},upstairs);
 await act(restore,'entities').click();await act(restore,'review').click();
 assert.ok(await act(restore,'save').isDisabled());
 assert.equal((await writeCalls(restore)).length,0);
 await restore.locator('#confirm-conversion').check();
 await save(restore);
 const restoredWeek=(await lastWrite(restore)).service_data.days;
 assert.equal(restoredWeek.Wednesday[0].source_time,'07:15');
 assert.equal(restoredWeek.Wednesday[1].source_time,'22:00');
 assert.deepEqual(restoredWeek.Thursday[0],{time:'07:15',temperature:21.111111});
 pass('Timed conversion keeps identical destination settings and copies precise temperatures to changed days');
 const restored=restoredWeek.Monday;
 assert.equal(restored[0].time,'08:15');
 assert.equal(restored[0].source_time,'07:15');
 assert.equal(restored[1].source_time,'22:00');
 await restore.close();
 pass('restoring an inactive week links moved and unchanged rows to their stored settings');

 const offGrid=await newPage('config_entry=account-a&entity='+upstairs);
 await ready(offGrid);
 await offGrid.evaluate(id=>{
   const s=window.__test.stores[id];s.time_step_minutes=15;s.days.Monday[0].time='07:10:00';
 },upstairs);
 await act(offGrid,'load').click();await editTemperature(offGrid,20);
 await act(offGrid,'review').click();await save(offGrid);
 assert.equal((await lastWrite(offGrid)).service_data.days.Monday[0].time,'07:10');
 pass('editing a setpoint preserves an explicitly returned off-grid legacy start time');
 await offGrid.evaluate(id=>Object.assign(window.__test.stores[id],{
   schedule_type:'Geofence',time_step_minutes:15,requires_conversion:true,
   geofence_settings:{home_temperature:20,away_temperature:16,has_sleep:true,
     sleep:{start_time:'22:10:00',end_time:'06:05:00',temperature:17},sleep_days:['Monday','Friday']}
 }),upstairs);
 await act(offGrid,'load').click();await control(offGrid,'geofence').click();
 await act(offGrid,'sleep-edit').click();await offGrid.getByLabel('Night temperature',{exact:true}).fill('18');
 await act(offGrid,'sleep-save').click();await act(offGrid,'review').click();await save(offGrid);
 const night=(await lastWrite(offGrid)).service_data.geofence.sleep;
 assert.equal(night.start_time.slice(0,5),'22:10');assert.equal(night.end_time.slice(0,5),'06:05');
 pass('temperature-only Sleep edits preserve native off-grid start and end times');
 await offGrid.close();

 const precision=await newPage('config_entry=account-a&entity='+upstairs);
 await ready(precision);
 // The HA service exposes exact Celsius; the device rounds the same values
 // to 21 °C on-screen. These two schedules represent 70 °F and 69.8 °F.
 const exactCelsius=21.111111;
 await precision.evaluate(({id,exact})=>{
   const days=window.__test.stores[id].days;
   days.Monday=[{time:'07:15:00',temperature:exact}];
   days.Tuesday=[{time:'07:15:00',temperature:21}];
 },{id:upstairs,exact:exactCelsius});
 await act(precision,'load').click();
 await precision.locator('.rw-value').filter({hasText:/^21 °C$/}).waitFor();
 const precisePeriod=await edit(precision);
 assert.equal(await precisePeriod.getByLabel('Temperature',{exact:true}).inputValue(),'21');
 await setStart(precisePeriod,'07:30');
 await precisePeriod.locator('[data-apply]').click();
 await act(precision,'review').click();await save(precision);
 assert.deepEqual((await lastWrite(precision)).service_data.days.Monday,[
   {time:'07:30',temperature:exactCelsius,source_time:'07:15'}
 ]);
 pass('a 70 °F period displays as 21 °C and a time-only edit retains its precise setpoint and source');

 // Align the target time so that only a sub-display-precision difference
 // distinguishes the source from the destination.
 await precision.evaluate(id=>{window.__test.stores[id].days.Tuesday[0].time='07:30:00';},upstairs);
 await act(precision,'load').click();await week(precision,'copy').click();
 const precisionCopy=dialog(precision);
 await precisionCopy.locator('[name=target][value=Tuesday]').check();
 await precisionCopy.locator('[data-apply]').click();
 await act(precision,'review').click();await save(precision);
 assert.deepEqual((await lastWrite(precision)).service_data.days,{Tuesday:[{time:'07:30',temperature:exactCelsius}]});
 pass('copy sends the precise setpoint even when the destination already displays the same temperature');

 await control(precision,'backup').click();
 const preciseDownload=precision.waitForEvent('download');await act(precision,'export').click();
 const preciseFile=fs.readFileSync(await (await preciseDownload).path());
 const exported=JSON.parse(preciseFile);
 assert.deepEqual(exported.days.Monday,[{time:'07:30',temperature:exactCelsius}]);
 assert.deepEqual(exported.days.Tuesday,exported.days.Monday);
 await goBack(precision);
 await precision.evaluate(id=>{window.__test.stores[id].days.Monday[0].temperature=21;},upstairs);
 await act(precision,'load').click();await control(precision,'backup').click();
 const writesBeforeRestore=(await writeCalls(precision)).length;
 await precision.locator('#file').setInputFiles({name:'precise-backup.json',mimeType:'application/json',buffer:preciseFile});
 await precision.getByText('Backup imported into draft only.',{exact:false}).waitFor();
 assert.equal((await writeCalls(precision)).length,writesBeforeRestore);
 await act(precision,'review').click();await save(precision);
 assert.deepEqual((await lastWrite(precision)).service_data.days,{Monday:[{time:'07:30',temperature:exactCelsius}]});
 pass('a cloud backup and reviewed JSON restore retain the exact temperature through a display-identical change');
 await precision.close();
 assert.deepEqual(errors,[]);
 pass('no browser JavaScript errors across panel, entry link or mode switch popup');
 console.log('Browser acceptance checks:',checks);
} finally {await browser?.close();await new Promise(resolve=>server.close(resolve));}
