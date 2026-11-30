from .registry import Module, register

register(
    Module('system', 'Modules & features', domain='core', required=True,
           description='Turns modules and features on and off; tells the apps what to show.'),
)
