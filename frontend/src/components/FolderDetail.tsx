import { Folder } from "../common/types";
import { getDateTime } from "../common/utilities";
import { filesize } from "filesize";
import {
  CircleStackIcon,
  ClockIcon,
  CheckCircleIcon,
  CloudIcon,
  CogIcon,
  TrashIcon,
  ExclamationTriangleIcon,
  FolderIcon,
} from "@heroicons/react/24/outline";
import { del } from "aws-amplify/api";
import { useNavigate, Link } from "react-router-dom";
import { useState } from "react";
import FileList from "./FileList";

interface FolderDetailProps {
  folder: Folder;
  onFolderDeleted?: (folder?: Folder) => void;
}

const statusColors = {
  gray: "bg-gray-100 text-gray-800 ring-gray-300",
  blue: "bg-blue-100 text-blue-800 ring-blue-300",
  green: "bg-green-100 text-green-800 ring-green-300",
  red: "bg-red-100 text-red-800 ring-red-300",
} as const;

const StatusBadge = ({
  icon: Icon,
  text,
  color,
  spin = false,
}: {
  icon: any;
  text: string;
  color: keyof typeof statusColors;
  spin?: boolean;
}) => (
  <span
    className={`inline-flex items-center px-2.5 py-1 rounded-full font-semibold text-xs ring-1 ${statusColors[color]} select-none`}
  >
    <Icon className={`w-4 h-4 mr-1 ${spin ? "animate-spin" : ""}`} />
    {text}
  </span>
);

const FolderDetail: React.FC<FolderDetailProps> = ({ folder, onFolderDeleted }) => {
  const navigate = useNavigate();
  const [deleteStatus, setDeleteStatus] = useState<"idle" | "deleting">("idle");

  const deleteFolder = async (e: React.MouseEvent<HTMLButtonElement>) => {
    e.preventDefault();
    setDeleteStatus("deleting");

    await del({
      apiName: "rag-app",
      path: `folders/${folder.folderId}`,
      options: { headers: { "Content-Type": "application/json" } },
    }).response;

    setDeleteStatus("idle");
    onFolderDeleted ? onFolderDeleted(folder) : navigate(`/`);
  };

  const renderStatus = () => {
    switch (folder.indexStatus) {
      case "WAITING":
        return <StatusBadge icon={CloudIcon} text="インデックス作成待ち" color="gray" />;
      case "PROCESSING":
        return <StatusBadge icon={CogIcon} text="インデックス作成中" color="blue" spin />;
      case "READY":
        return <StatusBadge icon={CheckCircleIcon} text="利用可能" color="green" />;
      case "FAILED":
        return <StatusBadge icon={ExclamationTriangleIcon} text="作成に失敗" color="red" />;
      default:
        return null;
    }
  };

  return (
    <div className="flex flex-col justify-between h-full text-gray-900">
      <div>
        <h3
          className="text-base font-semibold mb-2 truncate select-text"
          title={folder.folderName}
        >
          {folder.folderName}
        </h3>
        <div className="space-y-1 text-sm text-gray-600">
          <div className="flex items-center">
            <FolderIcon className="w-4 h-4 mr-2 text-gray-400" />
            <FileList files={folder.files} />
          </div>
          <div className="flex items-center">
            <CircleStackIcon className="w-4 h-4 mr-2 text-gray-400" />
            <span className="font-medium mr-1">サイズ:</span>
            <span>{filesize(Number(folder.folderSize))}</span>
          </div>
          <div className="flex items-center">
            <ClockIcon className="w-4 h-4 mr-2 text-gray-400" />
            <span className="font-medium mr-1">作成:</span>
            <span>{getDateTime(folder.created)}</span>
          </div>
        </div>
        <div className="mt-3">{renderStatus()}</div>
      </div>

      <div className="flex justify-end items-center gap-3 pt-3  border-gray-100 text-sm">
        {folder.indexStatus === "READY" && (
          <Link
            to={`/folders/${folder.folderId}/${folder.chats[0]?.chatId}/`}
            className="text-blue-600 hover:underline font-medium focus:outline-none focus:ring-2 focus:ring-blue-400 rounded"
          >
            チャットを開く
          </Link>
        )}

        {(folder.indexStatus === "READY" || folder.indexStatus === "FAILED") && (
          <button
            onClick={deleteFolder}
            disabled={deleteStatus === "deleting"}
            className={`flex items-center text-gray-600 hover:text-red-600 disabled:opacity-50 transition-colors duration-200 font-medium focus:outline-none focus:ring-2 focus:ring-red-400 rounded ${deleteStatus === "deleting" ? "cursor-wait" : "cursor-pointer"
              }`}
          >
            <TrashIcon
              className={`w-4 h-4 mr-1 ${deleteStatus === "deleting" ? "animate-spin" : ""
                }`}
              aria-hidden="true"
            />
            削除
          </button>
        )}
      </div>
    </div>
  );
};

export default FolderDetail;
