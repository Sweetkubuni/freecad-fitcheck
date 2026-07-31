"""Fit Check workbench - GUI registration.

Pick one closed edge loop on each of two bodies and check whether the
profile bounded by the second loop fits inside the profile bounded by
the first.  Green = fits with clearance >= tolerance, blue = fits but
tighter than the tolerance, red = interference.

NOTE: FreeCAD executes InitGui.py in a function scope, so module-level
names are NOT visible inside class bodies/methods here - every method
imports and computes what it needs locally.
"""

import FreeCADGui as Gui


class FitCheckWorkbench(Gui.Workbench):
    MenuText = "Fit Check"
    ToolTip = "Check whether one closed edge loop fits inside another"

    def __init__(self):
        import os
        import FreeCAD
        self.__class__.Icon = os.path.join(
            FreeCAD.getUserAppDataDir(), "Mod", "FitCheck",
            "resources", "fitcheck.svg")

    def Initialize(self):
        import os
        import sys
        import FreeCAD
        mod = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", "FitCheck")
        if mod not in sys.path:
            sys.path.insert(0, mod)
        from freecad_fitcheck import commands
        commands.register()
        self.appendToolbar("Fit Check", commands.COMMANDS)
        self.appendMenu("Fit &Check", commands.COMMANDS)

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(FitCheckWorkbench())
