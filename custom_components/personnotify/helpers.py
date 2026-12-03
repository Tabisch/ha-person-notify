"""Helpers shared by the personnotify integration."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import slugify

from .const import (
    ATTR_DEVICE_TRACKERS,
    ATTR_USER_ID,
    MOBILE_APP_DOMAIN,
    NOTIFY_DOMAIN,
    PERSON_DOMAIN,
)

# Key of the device name in a mobile_app config entry.
MOBILE_APP_DEVICE_NAME = "device_name"
# Platform and unique id suffix used by ha-notify-conversion.
NOTIFY_CONVERSION_PLATFORM = "ha-notify-conversion"
NOTIFY_CONVERSION_SUFFIX = "_convert"


def person_user_id(state: State | None) -> str | None:
    """Return the user_id of a person state, if the person is linked to a user."""
    if state is None:
        return None
    return state.attributes.get(ATTR_USER_ID)


def person_name(state: State) -> str:
    """Return the display name of a person state."""
    return state.name


def linked_persons(hass: HomeAssistant) -> list[State]:
    """Return all person states that are linked to a user."""
    return [
        state
        for state in hass.states.async_all(PERSON_DOMAIN)
        if person_user_id(state) is not None
    ]


def device_targets(
    hass: HomeAssistant, person: State
) -> tuple[list[str], list[str], list[str]]:
    """Find notify targets on the devices behind a person's device trackers.

    Returns (notify entity ids, legacy notify service names, all mobile app
    service names found). Legacy services cover mobile apps that have no notify
    entity of their own. Newer mobile apps have both an entity and a service
    that reach the same phone, so only the entity is used for those.
    """
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    entity_ids: list[str] = []
    services: list[str] = []
    found_services: list[str] = []
    # Config entries whose notify entity is already among entity_ids.
    entries_with_entity: set[str] = set()

    for tracker_id in person.attributes.get(ATTR_DEVICE_TRACKERS, []):
        tracker = ent_reg.async_get(tracker_id)
        if tracker is None or tracker.device_id is None:
            continue

        for entity in er.async_entries_for_device(ent_reg, tracker.device_id):
            if entity.domain != NOTIFY_DOMAIN:
                continue
            if entity.entity_id not in entity_ids:
                entity_ids.append(entity.entity_id)
            if entity.config_entry_id is not None:
                entries_with_entity.add(entity.config_entry_id)

        device = dev_reg.async_get(tracker.device_id)
        if device is None:
            continue
        for entry_id in device.config_entries:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.domain != MOBILE_APP_DOMAIN:
                continue
            device_name = entry.data.get(MOBILE_APP_DEVICE_NAME)
            if not device_name:
                continue
            service = f"{MOBILE_APP_DOMAIN}_{slugify(device_name)}"
            if service in found_services or not hass.services.has_service(
                NOTIFY_DOMAIN, service
            ):
                continue
            found_services.append(service)
            # The app's notify entity sends to the same phone.
            if entry_id not in entries_with_entity:
                services.append(service)

    return entity_ids, services, found_services


def converted_entity_ids(hass: HomeAssistant, services: list[str]) -> set[str]:
    """Return ha-notify-conversion entities that wrap any of these services."""
    ent_reg = er.async_get(hass)
    result = set()
    for service in services:
        entity_id = ent_reg.async_get_entity_id(
            NOTIFY_DOMAIN,
            NOTIFY_CONVERSION_PLATFORM,
            f"{service}{NOTIFY_CONVERSION_SUFFIX}",
        )
        if entity_id is not None:
            result.add(entity_id)
    return result
