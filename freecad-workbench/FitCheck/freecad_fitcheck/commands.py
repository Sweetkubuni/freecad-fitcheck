"""GUI commands for the Fit Check workbench."""

import os

import FreeCAD as App
import FreeCADGui as Gui

_ICONS = os.path.join(App.getUserAppDataDir(), "Mod", "FitCheck", "resources")

COMMANDS = ["FitCheck_Open"]


class CmdOpen:

    def GetResources(self):
        return {"Pixmap": os.path.join(_ICONS, "fitcheck.svg"),
                "MenuText": "Check fit...",
                "ToolTip": "Pick two closed edge loops and check whether "
                           "the second (inner) fits inside the first "
                           "(outer)"}

    def Activated(self):
        from . import dialog
        dialog.show_dialog()

    def IsActive(self):
        return True


def register():
    Gui.addCommand("FitCheck_Open", CmdOpen())
