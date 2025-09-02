import React, { useState, useEffect, KeyboardEvent } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { get, post } from "aws-amplify/api";
import { Chat, statusResult } from "../common/types";
import ChatSidebar from "../components/ChatSidebar";
import ChatWindow from "../components/ChatWindow";
import LoadingGrid from "../../public/loading-grid.svg";

const Folder: React.FC = () => {
  const params = useParams();
  const navigate = useNavigate();

  const [chat, setChat] = useState<Chat | null>(null);
  const [loading, setLoading] = React.useState<string>("idle");
  const [messageStatus, setMessageStatus] = useState<string>("idle");
  const [chatListStatus, setChatListStatus] = useState<
    "idle" | "loading"
  >("idle");
  const [prompt, setPrompt] = useState("");
  const [mode, setMode] = useState<"retrieve" | "generate">("generate");

  const fetchData = async (chatId = params.chatId) => {
    setLoading("loading");
    const response = await get({
      apiName: "rag-app",
      path: `folders/${params.folderId}/${chatId}`
    }).response
    const chat = await response.body.json() as unknown as Chat
    setChat(chat);
    setLoading("idle");
  };

  useEffect(() => {
    fetchData();
  }, []);

  const handlePromptChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    setPrompt(event.target.value);
  };

  const addChat = async () => {
    setChatListStatus("loading");
    const response = await post({
      apiName: "rag-app",
      path: `folders/${params.folderId}`
    }).response;
    const newChat = await response.body.json() as unknown as Chat;
    fetchData(newChat.chatId);
    navigate(`/folders/${params.folderId}/${newChat.chatId}`);
    setChatListStatus("idle");
  };

  const switchChat = (e: React.MouseEvent<HTMLButtonElement>) => {
    const targetButton = e.target as HTMLButtonElement;
    navigate(`/folders/${params.folderId}/${targetButton.id}`);
    fetchData(targetButton.id);
  };

  const handleKeyPress = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key == "Enter") {
      submitMessage();
    }
  };

  const submitMessage = async () => {
    if (!chat) return;

    setMessageStatus("loading");
    setPrompt("");
    // 1. プレビューを表示
    const previewMessage = {
      content: prompt,
      role: "user" as const,
      timestamp: "1234",
      mode,
    };

    const updatedChat = {
      ...chat,
      messages: [...chat.messages, previewMessage],
    };

    setChat(updatedChat);

    // 2. Lambda①に送信 → 処理IDを受け取る
    const response = await post({
      apiName: "rag-app",
      path: `search/${params.folderId}/${params.chatId}`,
      options: {
        body: {
          prompt,
          mode,
        },
      },
    }).response;

    const json = await response.body.json() as unknown as { requestId: string };
    const requestId = json?.requestId;

    console.log("Request ID:", requestId);



    // 3. ポーリング開始
    pollMessageStatus(requestId);
  };

  const pollMessageStatus = async (requestId: string) => {
    const maxAttempts = 20;
    let attempts = 0;
    const interval = 3000; // 3秒ごとにチェック

    const poll = async () => {
      if (attempts >= maxAttempts) {
        setMessageStatus("idle");
        console.error("タイムアウト: 応答なし");
        return;
      }

      attempts += 1;

      try {
        const response = await get({
          apiName: "rag-app",
          path: `/polling_request_status/${requestId}`,
        }).response;

        const statusResult = await response.body.json() as unknown as statusResult;
        console.log("ポーリング結果:", statusResult);

        if (statusResult.status === "SUCCEEDED") {
          fetchData(chat?.chatId);
          setMessageStatus("idle");
        } else if (statusResult.status === "FAILED") {
          fetchData(chat?.chatId);
          setMessageStatus("idle");
        } else {
          // 継続 → 再ポーリング
          setTimeout(poll, interval);
        }
      } catch (err) {
        console.error("ポーリングエラー:", err);
        setMessageStatus("idle");
      }
    };

    poll();
  };

  return (
    <div className="">
      {loading === "loading" && !chat && (
        <div className="flex flex-col items-center mt-6">
          <img src={LoadingGrid} width={40} />
        </div>
      )}
      {chat && (
        <div className="grid grid-cols-12 border border-gray-200 rounded-lg">
          <ChatSidebar
            chat={chat}
            params={params}
            addChat={addChat}
            switchChat={switchChat}
            chatListStatus={chatListStatus}
          />

          <ChatWindow
            prompt={prompt}
            chat={chat}
            messageStatus={messageStatus}
            mode={mode}
            submitMessage={submitMessage}
            handleKeyPress={handleKeyPress}
            handlePromptChange={handlePromptChange}
            setMode={setMode}
          />
        </div>
      )}
    </div>
  );
};

export default Folder;
