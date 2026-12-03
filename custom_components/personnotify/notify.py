"""Notify entities, one per person that is linked to a user."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.notify import NotifyEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ATTR_DEVICE_TRACKERS,
    ATTR_USER_ID,
    CONF_AUTO_TARGETS,
    CONF_TARGETS,
    DOMAIN,
    NOTIFY_DOMAIN,
    PERSON_DOMAIN,
)
from .helpers import (
    converted_entity_ids,
    device_targets,
    linked_persons,
    person_name,
    person_user_id,
)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Create a notify entity per person and keep the set in sync."""
    entities: dict[str, PersonNotifyEntity] = {}

    @callback
    def _add(person: State) -> None:
        user_id = person_user_id(person)
        if user_id is None:
            return
        if (entity := entities.get(user_id)) is not None:
            entity.async_update_person(person)
            return
        _LOGGER.debug("Adding notify entity for user %s", user_id)
        entity = PersonNotifyEntity(entry, person)
        entities[user_id] = entity
        async_add_entities([entity])

    async def _async_remove(user_id: str, person_entity_id: str) -> None:
        # Another person can still be linked to the same user.
        for person in linked_persons(hass):
            if person_user_id(person) == user_id:
                entities[user_id].async_update_person(person)
                return

        ent_reg = er.async_get(hass)
        # A person that was deleted is gone from the entity registry too. If
        # the registry still knows it, the person is only being reloaded.
        if (
            hass.states.get(person_entity_id) is None
            and ent_reg.async_get(person_entity_id) is not None
        ):
            return

        entity = entities.pop(user_id, None)
        if entity is None:
            return
        _LOGGER.debug("Removing notify entity for user %s", user_id)
        if entity.registry_entry is not None:
            ent_reg.async_remove(entity.entity_id)
        else:
            await entity.async_remove(force_remove=True)

    for person in linked_persons(hass):
        _add(person)

    @callback
    def _person_filter(event_data: EventStateChangedData) -> bool:
        if not event_data["entity_id"].startswith(f"{PERSON_DOMAIN}."):
            return False
        old = event_data["old_state"]
        new = event_data["new_state"]
        if old is None or new is None:
            return True
        # Ignore location updates.
        return (
            person_user_id(old) != person_user_id(new)
            or person_name(old) != person_name(new)
            or old.attributes.get(ATTR_DEVICE_TRACKERS)
            != new.attributes.get(ATTR_DEVICE_TRACKERS)
        )

    @callback
    def _person_changed(event: Event[EventStateChangedData]) -> None:
        old = event.data["old_state"]
        new = event.data["new_state"]
        if new is not None:
            _add(new)
        old_user_id = person_user_id(old)
        if old_user_id is not None and old_user_id != person_user_id(new):
            entry.async_create_task(
                hass, _async_remove(old_user_id, event.data["entity_id"])
            )

    entry.async_on_unload(
        hass.bus.async_listen(
            EVENT_STATE_CHANGED, _person_changed, event_filter=_person_filter
        )
    )


class PersonNotifyEntity(NotifyEntity):
    """Sends a message to every notify target of one person."""

    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, person: State) -> None:
        self._entry = entry
        self._person = person
        self._user_id: str = person_user_id(person)
        self._attr_unique_id = self._user_id
        self._attr_name = person_name(person)

    @callback
    def async_update_person(self, person: State) -> None:
        """Follow renames and device tracker changes of the person."""
        self._person = person
        self._attr_name = person_name(person)
        if self.hass is not None and self.entity_id:
            self.async_write_ha_state()

    @property
    def user_id(self) -> str:
        return self._user_id

    def _targets(self) -> tuple[list[str], list[str]]:
        """Return (notify entity ids, legacy notify services) to send to."""
        options = self._entry.options
        entity_ids: list[str] = list(
            options.get(CONF_TARGETS, {}).get(self._user_id, [])
        )
        services: list[str] = []

        if options.get(CONF_AUTO_TARGETS, True):
            device_entity_ids, services, app_services = device_targets(
                self.hass, self._person
            )
            entity_ids += [e for e in device_entity_ids if e not in entity_ids]
            # Don't send twice through an ha-notify-conversion wrapper of a
            # mobile app service, even when the app's entity is used instead.
            wrapped = converted_entity_ids(self.hass, app_services)
            entity_ids = [e for e in entity_ids if e not in wrapped]

        # Never send to ourselves.
        entity_ids = [e for e in entity_ids if e != self.entity_id]
        return entity_ids, services

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        entity_ids, services = self._targets()
        return {
            ATTR_USER_ID: self._user_id,
            "person": self._person.entity_id,
            "targets": entity_ids + [f"{NOTIFY_DOMAIN}.{s}" for s in services],
        }

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        entity_ids, services = self._targets()
        data: dict[str, Any] = {"message": message}
        if title:
            data["title"] = title

        if not entity_ids and not services:
            _LOGGER.warning("%s has no notify targets", self.entity_id)
            return

        if entity_ids:
            await self.hass.services.async_call(
                NOTIFY_DOMAIN,
                "send_message",
                dict(data),
                target={"entity_id": entity_ids},
                blocking=True,
                context=self._context,
            )
        for service in services:
            await self.hass.services.async_call(
                NOTIFY_DOMAIN, service, dict(data), blocking=True, context=self._context
            )
