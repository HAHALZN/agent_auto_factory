type ConversationMessageLike = {
  role: 'user' | 'assistant'
  content: string
}

type SequencedConversationMessage = ConversationMessageLike & {
  id: string
  sequence: number
}

function normalizedMessageContent(content: string): string {
  return content.replace(/\s+/g, ' ').trim()
}

/**
 * Hide only the persisted copy of the initial user message when the requirement
 * router has already rendered that same message before handing off to a newly
 * created design session.
 *
 * Sequence 1 is significant: a user may intentionally send the same text again
 * in a later design turn, and that later message must remain visible.
 */
export function designMessagesAfterHandoff<
  DesignMessage extends SequencedConversationMessage,
>(
  routeMessages: readonly ConversationMessageLike[],
  designMessages: readonly DesignMessage[],
): DesignMessage[] {
  const initialDesignUserMessage = designMessages.find(
    (message) => message.sequence === 1 && message.role === 'user',
  )
  if (!initialDesignUserMessage) return [...designMessages]

  const initialContent = normalizedMessageContent(initialDesignUserMessage.content)
  const alreadyRenderedByRouter = routeMessages.some(
    (message) =>
      message.role === 'user'
      && normalizedMessageContent(message.content) === initialContent,
  )
  if (!alreadyRenderedByRouter) return [...designMessages]

  return designMessages.filter((message) => message.id !== initialDesignUserMessage.id)
}
