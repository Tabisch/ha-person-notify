"""The personnotify integration."""

from __future__ import annotations

import asyncio
import logging

from hawhodid import WhoDid

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, ServiceCall, State, callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)

PERSON_DOMAIN = "person"
GROUP_DOMAIN = "group"
ATTR_USER_ID = "user_id"
ATTR_FRIENDLY_NAME = "friendly_name"


def _person_user_id(state: State | None) -> str | None:
    """Return the user_id of a person state, if the person is linked to a user."""
    if state is None:
        return None
    return state.attributes.get(ATTR_USER_ID)


def _person_name(state: State) -> str:
    return state.attributes.get(ATTR_FRIENDLY_NAME) or state.object_id


def _group_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return the notify group config entries created by this integration."""
    return [
        entry
        for entry in hass.config_entries.async_entries(domain=GROUP_DOMAIN)
        if entry.source == DOMAIN
    ]


def _group_entry_for_user(hass: HomeAssistant, user_id: str) -> ConfigEntry | None:
    for entry in _group_entries(hass):
        if entry.data.get(ATTR_USER_ID) == user_id:
            return entry
    return None


def _persons_for_user(hass: HomeAssistant, user_id: str) -> list[State]:
    return [
        state
        for state in hass.states.async_all(PERSON_DOMAIN)
        if _person_user_id(state) == user_id
    ]


async def createEntry(hass: HomeAssistant, person_entity: State) -> None:
    user_id = person_entity.attributes[ATTR_USER_ID]
    name = _person_name(person_entity)

    _LOGGER.debug(f"Creating notify group for user {user_id}")

    entry = ConfigEntry(
        domain=GROUP_DOMAIN,
        data={ATTR_USER_ID: user_id},
        version=1,
        minor_version=1,
        title=name,
        source=DOMAIN,
        discovery_keys={},
        options={
            "entities": [],
            "group_type": "notify",
            "hide_members": False,
            "name": name,
        },
        unique_id=None,
        subentries_data=[],
    )

    await hass.config_entries.async_add(entry=entry)


async def _async_ensure_group(hass: HomeAssistant, person: State) -> None:
    """Create the notify group for a person, or rename it to match the person."""
    user_id = _person_user_id(person)
    if user_id is None:
        return

    entry = _group_entry_for_user(hass, user_id)
    if entry is None:
        await createEntry(hass=hass, person_entity=person)
        return

    name = _person_name(person)
    if entry.title == name and entry.options.get("name") == name:
        return

    _LOGGER.debug(f"Renaming notify group for user {user_id} to {name}")
    hass.config_entries.async_update_entry(
        entry, title=name, options={**entry.options, "name": name}
    )
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_remove_group_if_orphaned(
    hass: HomeAssistant, user_id: str, person_entity_id: str
) -> None:
    """Remove a user's notify group once no person is linked to that user."""
    if _persons_for_user(hass, user_id):
        return

    # A person that was deleted is also gone from the entity registry. If the
    # registry still knows the entity it is only being reloaded, and removing
    # the group would throw away the targets the user configured in it.
    if (
        person_entity_id
        and hass.states.get(person_entity_id) is None
        and er.async_get(hass).async_get(person_entity_id) is not None
    ):
        return

    entry = _group_entry_for_user(hass, user_id)
    if entry is None:
        return

    _LOGGER.debug(f"Removing notify group for user {user_id}")
    await hass.config_entries.async_remove(entry.entry_id)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    _LOGGER.info(f"The {__name__} component is ready!")

    # Start tracking event contexts now so automation-triggered calls can be
    # traced back to a user from the first call on.
    WhoDid(hass=hass)

    # Persons and groups can change while a previous change is still being
    # applied; process them one at a time so no duplicate groups are created.
    sync_lock = asyncio.Lock()

    async def _async_sync_person(old: State | None, new: State | None) -> None:
        async with sync_lock:
            if new is not None:
                await _async_ensure_group(hass, new)

            old_user_id = _person_user_id(old)
            if old_user_id is not None and old_user_id != _person_user_id(new):
                entity_id = (old or new).entity_id
                await _async_remove_group_if_orphaned(hass, old_user_id, entity_id)

    @callback
    def _person_filter(event_data: EventStateChangedData) -> bool:
        if not event_data["entity_id"].startswith(f"{PERSON_DOMAIN}."):
            return False
        old = event_data["old_state"]
        new = event_data["new_state"]
        # Ignore location updates; only react to persons being added, removed,
        # linked to another user or renamed.
        if old is None or new is None:
            return True
        return _person_user_id(old) != _person_user_id(new) or _person_name(
            old
        ) != _person_name(new)

    @callback
    def _person_changed(event: Event[EventStateChangedData]) -> None:
        hass.async_create_task(
            _async_sync_person(event.data["old_state"], event.data["new_state"]),
            eager_start=False,
        )

    hass.bus.async_listen(EVENT_STATE_CHANGED, _person_changed, event_filter=_person_filter)

    async with sync_lock:
        for person in hass.states.async_all(PERSON_DOMAIN):
            await _async_ensure_group(hass, person)

    async def handle_send_message_dynamic(call: ServiceCall):
        whodidInstance = WhoDid(hass=call.hass)

        userid = await whodidInstance.getUserId(context=call.context)

        if userid == None:
            return

        entry = _group_entry_for_user(call.hass, userid)
        if entry is None:
            return

        entity_ids = [
            entity.entity_id
            for entity in er.async_entries_for_config_entry(
                er.async_get(call.hass), entry.entry_id
            )
            if entity.domain == "notify"
        ]
        if not entity_ids:
            return

        _LOGGER.debug(f"Notifiy user with user_id {userid}")

        await call.hass.services.async_call(
            domain="notify",
            service="send_message",
            target={"entity_id": entity_ids},
            service_data={"title": "", "message": call.data["message"]},
        )

    hass.services.async_register(
        DOMAIN, "sendmessagedynamic", handle_send_message_dynamic
    )

    return True
