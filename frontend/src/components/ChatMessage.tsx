import { Message } from "../common/types";
import AssistantMessage from "./AssistantMessage";
import UserMessage from "./UserMessage";

interface ChatMessageProps {
    message: Message;
}

function ChatMessage({ message }: ChatMessageProps) {
    if (message.role === 'assistant') {
        return <AssistantMessage message={message} />;
    } else if (message.role === 'user') {
        return <UserMessage message={message} />;
    } else {
        return null;
    }
}

export default ChatMessage;
