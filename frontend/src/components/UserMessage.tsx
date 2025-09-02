import type { Message } from "../common/types";

interface UserMessageProps {
    message: Message;
}

function UserMessage({ message }: UserMessageProps) {
    return (
        <div className="justify-self-end w-fit rounded border border-gray-100 px-5 py-3.5 text-gray-800 bg-slate-100">
            <div className="prose">
                {message.content}
            </div>
        </div>
    );
}

export default UserMessage;
