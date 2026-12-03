import assert from 'node:assert/strict';
import test from 'node:test';
import {
  DAYS, ResideoScheduleEditor, normalizedDays,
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
      _selected:hot ? 'water_heater.office' : 'climate.office',
      _baseline:{revision:'current', schedule_type:'Timed', temperature_unit:'Celsius',
        temperature_limits:[5,35], days}, _draft:normalizedDays(days), render() {},
    });
  }
  function load(target, input) {
    return target._importFile({text:async () => JSON.stringify({...backup, days:input})});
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
