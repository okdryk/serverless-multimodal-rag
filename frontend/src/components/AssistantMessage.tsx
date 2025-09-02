import { useState } from "react";
import { FaChevronDown, FaChevronRight } from "react-icons/fa";
import ReactMarkdown from "react-markdown";
import type { Components } from "react-markdown";
import type { Message, ChunkDetail } from "../common/types";
import { getDateTime } from "../common/utilities";

interface AssistantMessageProps {
    message: Message;
}

const components: Components = {
    h1: ({ node, ...props }) => <h1 className="text-3xl font-bold mb-4 mt-6" {...props} />,
    h2: ({ node, ...props }) => <h2 className="text-2xl font-semibold mb-3 mt-5" {...props} />,
    h3: ({ node, ...props }) => <h3 className="text-xl font-medium mb-2 mt-4" {...props} />,
    h4: ({ node, ...props }) => <h4 className="text-lg font-medium mb-2 mt-4" {...props} />,
    h5: ({ node, ...props }) => <h5 className="text-base font-semibold mb-2 mt-4" {...props} />,
    h6: ({ node, ...props }) => <h6 className="text-sm font-semibold mb-2 mt-4 uppercase tracking-wider text-gray-500" {...props} />,
    p: ({ node, ...props }) => <p className="mb-4 leading-relaxed text-gray-800" {...props} />,
    strong: ({ node, ...props }) => <strong className="font-bold text-gray-900" {...props} />,
    em: ({ node, ...props }) => <em className="italic text-gray-700" {...props} />,
    ul: ({ node, ...props }) => <ul className="list-disc pl-6 mb-4 text-gray-800" {...props} />,
    ol: ({ node, ...props }) => <ol className="list-decimal pl-6 mb-4 text-gray-800" {...props} />,
    li: ({ node, ...props }) => <li className="mb-1" {...props} />,
    blockquote: ({ node, ...props }) => (
        <blockquote className="border-l-4 border-gray-300 pl-4 italic text-gray-600 my-4" {...props} />
    ),
    code({ node, inline, className, children, ...props }: any) {
        return inline ? (
            <code className="bg-gray-100 text-sm px-1 rounded text-purple-700 font-mono" {...props}>
                {children}
            </code>
        ) : (
            <pre className="bg-gray-800 text-gray-100 text-sm p-4 rounded mb-4 overflow-x-auto">
                <code className="font-mono" {...props}>
                    {children}
                </code>
            </pre>
        );
    },
};

const modeLabels = {
    generate: '詳細情報：',
    retrieve: '検索結果：',
};

function AssistantMessage({ message }: AssistantMessageProps) {
    const [openChunks, setOpenChunks] = useState<boolean[]>([]);

    const toggleChunkDetail = (index: number) => {
        setOpenChunks(prevState => {
            const newState = [...prevState];
            newState[index] = !newState[index];
            return newState;
        });
    };


    return (
        <div className="justify-self-start w-full max-w-3xl rounded border border-gray-100 px-5 py-3.5 text-gray-800 bg-white shadow-lg">
            <div className="prose">
                <ReactMarkdown components={components}>
                    {message.content}
                </ReactMarkdown>

                {/* ChunkDetailsセクション */}
                <div className="mt-6">
                    <h4 className="font-semibold text-gray-700">
                        {modeLabels[message.mode] || '詳細情報：'}
                    </h4>
                    <div className="space-y-2">
                        {message.chunkDetails?.map((chunkDetail: ChunkDetail, index) => (
                            <div key={index}>
                                {/* アコーディオンのヘッダー */}
                                <div
                                    className="flex items-center cursor-pointer text-gray-800 hover:text-gray-600"
                                    onClick={() => toggleChunkDetail(index)}
                                >
                                    <div className="mr-2">
                                        {openChunks[index] ? (
                                            <FaChevronDown className="text-lg" />
                                        ) : (
                                            <FaChevronRight className="text-lg" />
                                        )}
                                    </div>
                                    <div className="">{chunkDetail.subfolderPath + chunkDetail.fileName}</div>
                                </div>

                                {/* アコーディオンの内容 */}
                                {openChunks[index] && (
                                    <div className="p-4 border rounded-md border-gray-200 bg-gray-50 mt-2">
                                        <div className="text-gray-800">{chunkDetail.text}</div>
                                        {/* スコアとその他の情報 */}
                                        <div className="mt-2 text-sm text-gray-600">
                                            <p><strong>Score:</strong> {chunkDetail.score}</p>
                                            <p><strong>Chunk Index:</strong> {chunkDetail.chunkIndex}</p>
                                        </div>
                                    </div>
                                )}
                            </div>
                        ))}
                    </div>
                </div>
                <div className="mt-3 text-xs text-gray-400">{getDateTime(message.timestamp)}</div>
            </div>
        </div>
    );
}

export default AssistantMessage;
