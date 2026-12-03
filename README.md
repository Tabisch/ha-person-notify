# ha-person-notify

This integration has the goal to provides a more user/person centric way of notifying users. 

## Features
- A notify entity for every person that is linked to a user (for example `notify.alice`).
  - It stays in sync with your persons: adding, renaming or deleting a person (or unlinking its user) updates the entities right away, no restart needed.
  - Messages go to the notify entities and mobile apps on the devices of the person's device trackers, plus any extra notify entities you pick in the options.
  - A phone that has both a mobile app notify entity and a `notify.mobile_app_*` action gets the message once, through the entity.
- Action sendmessagedynamic: Send a message to the user, that was responsible for triggering an automation.

## Setup
Add the integration under Settings > Devices & services > Add integration > personnotify. \
`personnotify:` in configuration.yaml is deprecated and will be removed in a future version. It is still imported into the integration for now, and Home Assistant shows a repair warning until you remove it.

## How to use
### Notify entities
Every person linked to a user gets a `notify` entity named after the person. \
Its `targets` attribute shows where messages will be sent. \
Open the integration's options to pick extra notify entities per person, or to turn off sending to the person's devices.

### Action
Add the `sendmessagedynamic` action to your automation. \
The action should figure out, where to send the message.
<img width="1357" height="510" alt="image" src="https://github.com/user-attachments/assets/5dd69d4b-62ef-4e85-87ed-6b3e48ac2d58" />

### Upgrading from 0.0.x
Older versions created a notify group helper per person. On the first start these groups are replaced by the new entities: their members become the person's extra targets, and the new entity takes over the group's entity id, so automations keep working.

## Implementation
Each notify entity uses the person's user_id as its unique id. \
This ties the entity back to the exact user, even if the person is renamed.

The sendmessagedynamic action relies my ha-whodid package. \
If a message isnt sent, the fault is probably there. \
https://github.com/Tabisch/ha-whodid

## MISC
If most or all your notify are services you can try this integration. \
https://github.com/Tabisch/ha-notify-conversion \
This let's you "convert" notify services to notify entities.
