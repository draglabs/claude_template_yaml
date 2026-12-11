"""The framework's agents, by the names its package gives them on a board: the one place they are written.

A press hands a ticket to one (presses.KINDS), a planning ticket is the Strategist's (planning), and a lane goes by whose a ticket is
(lanes). An agent is found on a board by its name, among the agents the board step reads.
"""
REFACTOR = "FW_Refactor_Developer"
LEAD = "FW_Paperclip_Lead"
STRATEGIST = "FW_Strategist"
# Who builds: a ticket of anyone else, or of nobody, in the In progress lane names its holder (qa-service.md, "Whose a ticket is").
BUILDERS = ("FW_Parallel_Developer", "FW_Orchestrator")
