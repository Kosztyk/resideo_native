import assert from 'node:assert/strict';
import test from 'node:test';
import {
  DAYS, ResideoScheduleEditor, normalizedDays, makeSaveRequest,
} from '../custom_components/resideo_native/www/schedule-editor.js';

for (const hot of [false, true]) {
  const kind = hot ? 'hot_water' : 'heating';
  const periods = hot
    ? [{time:'07:00', state:'On'}, {time:'08:00', state:'Off'}]
    : [{time:'07:00', temperature:20}];
  const days = Object.fromEntries(DAYS.map(day => [day, structuredClone(periods)]));
  const backup = {format:'resideo-native-schedule-v1', schedule_kind:kind,
    temperature_unit:'Celsius', schedule_type:'Timed', days};
  function editor() {
    return Object.assign(Object.create(ResideoScheduleEditor.prototype), {
      _enabledReview:null, _targetMode:null, _selected:hot ? 'water_heater.office' : 'climate.office',
      _baseline:{revision:'current', schedule_type:'Timed', temperature_unit:'Celsius',
        temperature_limits:[5,35], days}, _draft:normalizedDays(days), render() {},
    });
  }
  function load(target, input) {
    return target._importFile({text:async () => JSON.stringify({...backup, days:input})});
  }
  if (hot) {
    test('water import never borrows a removed transition’s native settings for a new clock', async () => {
      const target = editor();
      target._baseline.days = {...days, Monday:[
        {time:'06:30:00', state:'On'}, {time:'08:00:00', state:'Off'},
      ]};
      await load(target, days);
      const request = makeSaveRequest(target._selected, target._baseline, target._draft);
      assert.deepEqual(request.service_data.days, {Monday:[
        {time:'07:00', state:'On', source_time:null}, {time:'08:00', state:'Off'},
      ]});
    });
  } else {
    test('active Timed import keeps only destination clocks and explains removed settings', async () => {
      const target = editor();
      target._baseline.days = {...days, Monday:[
        {time:'06:07:00', temperature:19}, {time:'22:30:00', temperature:16},
      ]};
      await load(target, {...days, Monday:[
        {time:'06:07', temperature:20}, {time:'12:00', temperature:18},
      ]});
      const request = makeSaveRequest(target._selected, target._baseline, target._draft);
      assert.deepEqual(request.service_data.days, {Monday:[
        {time:'06:07', temperature:20}, {time:'12:00', temperature:18, source_time:null},
      ]});
      const review = target._reviewHTML();
      assert.match(review, /Fan and room priority/);
      assert.match(review, /06:07 will keep/);
      assert.match(review, /12:00 will start without/);
      assert.match(review, /22:30 will be removed/);
    });

    test('multiple replacements never infer moves or borrow settings from another day', async () => {
      const target = editor();
      target._baseline.days = {...days, Monday:[
        {time:'06:30', temperature:19}, {time:'22:30', temperature:16},
      ]};
      await load(target, {...days, Monday:[
        {time:'07:00', temperature:20}, {time:'21:00', temperature:18},
      ]});
      const request = makeSaveRequest(target._selected, target._baseline, target._draft);
      assert.deepEqual(request.service_data.days, {Monday:[
        {time:'07:00', temperature:20, source_time:null},
        {time:'21:00', temperature:18, source_time:null},
      ]});
      assert.match(target._reviewHTML(), /06:30, 22:30 will be removed/);
    });

    test('review distinguishes a deliberate move from an imported replacement', () => {
      const target = editor();
      target._draft.Monday = [{time:'09:00', temperature:20, source_time:'07:00'}];
      assert.match(target._reviewHTML(), /07:00 → 09:00 will keep/);
      assert.doesNotMatch(target._reviewHTML(), /will be removed/);
    });
  }
  test(kind + ' rejects an omitted day without changing the draft', async () => {
    for (const day of DAYS) {
      const target = editor();
      target._draft.Monday[0].time = '06:00';
      const before = structuredClone(target._draft);
      const partial = structuredClone(days);
      delete partial[day];
      await load(target, partial);
      assert.equal(target._messageType, 'error');
      assert.match(target._message, /seven days/i);
      assert.deepEqual(target._draft, before);
    }
  });
  test(kind + ' accepts an explicitly empty day', async () => {
    const target = editor();
    await load(target, {...days, Wednesday:[]});
    assert.match(target._message, /imported into draft/i);
    assert.deepEqual(target._draft.Wednesday, []);
  });
}
