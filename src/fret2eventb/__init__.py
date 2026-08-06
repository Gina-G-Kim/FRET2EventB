"""FRET2EventB: translate FRETish requirements into a checkable Event-B model.

The package is organised by pipeline stage:

``fretish``   parse the FRET JSON export into a requirement abstract syntax tree
``eventb``    translate that tree into an Event-B model and serialise it for Rodin
``analysis``  consistency pre-check and rodin-headless log interpretation
``report``    traceability matrices and Markdown reports
"""

__version__ = "1.0.0"
