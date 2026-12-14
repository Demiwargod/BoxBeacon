"""
Tests for app/collectors/homeassistant.py - how unavailable entities are reported.

The tile says how many entities are unavailable and of which types, so the
biggest group stands out. No Home Assistant is needed: the tests pass in
made-up entities.
"""

from app.collectors.homeassistant import unavailable_summary


def test_unavailable_entities_are_counted_by_type():
    entities = [{"entity_id": "sensor.a"}] * 3 + [{"entity_id": "switch.b"}] * 2 + [{"entity_id": "light.c"}] \
        + [{"entity_id": "fan.d"}] + [{"entity_id": "lock.e"}]
    assert unavailable_summary(entities) == "8 unavailable: 3 sensor, 2 switch, 1 light and 2 more types"
    assert unavailable_summary([]) == "0 unavailable"
