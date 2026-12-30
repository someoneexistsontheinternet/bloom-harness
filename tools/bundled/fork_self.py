INTERACTIVE = True


async def run(
    tool,
    question: str,
    checkpoint_turn: str | None = None,
    include_response: bool = True,
    terra: bool = True,
):
    """Start a focused self-fork under your identity. By default use this decision input plus its recorded response and immediate call acknowledgments. checkpoint_turn selects an earlier completed turn (a full ID or tNUMBER from trace_tree); include_response=False selects its pre-decision input. Historical calls are never replayed. terra=False delivers inputs directly for a review using supplied or saved context. A leaf may request one ancestral checkpoint audit, never a new forward investigation. Give the question, useful evidence, work retained elsewhere and a useful return condition. Use this as new substantial questions emerge; it may share an explain_self batch with your own independent tools. Creation returns a handle immediately and later findings reach your inbox. New historical checks return an assessment before retirement; a blocked check notifies its parent without automatic retry. This does not create a persistent specialist."""
    return await tool.request(
        "fork_self",
        question=question,
        checkpoint_turn=checkpoint_turn,
        include_response=include_response,
        terra=terra,
    )
