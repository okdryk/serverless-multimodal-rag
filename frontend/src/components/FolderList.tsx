import { useState, useEffect } from "react";
import { get } from "aws-amplify/api";
import FolderDetail from "./FolderDetail";
import { ArrowPathRoundedSquareIcon } from "@heroicons/react/24/outline";
import { Folder } from "../common/types";
import Loading from "../../public/loading-grid.svg";

const FolderList: React.FC = () => {
  const [folders, setFolders] = useState<Folder[]>([]);
  const [listStatus, setListStatus] = useState<string>("idle");

  const fetchData = async () => {
    setListStatus("loading");
    const response = await get({
      apiName: "rag-app",
      path: "folders"

    }).response;
    console.log("Response: ", response);
    const folders = await response.body.json() as unknown as Folder[]
    console.log("Parsed folders: ", folders);
    setListStatus("idle");
    setFolders(folders);
  };

  useEffect(() => {
    fetchData();
  }, []);

  return (
    <div>
      <div className="flex justify-between pt-6 pb-4">
        <h2 className="text-2xl font-bold">マイフォルダ</h2>
        <button
          onClick={fetchData}
          type="button"
          className="text-gray-700 border border-gray-700 hover:bg-gray-700 hover:text-white focus:ring-4 focus:outline-none focus:ring-blue-300 font-medium rounded-lg text-sm p-2 text-center inline-flex items-center"
        >
          <ArrowPathRoundedSquareIcon
            className={`w-5 h-5 ${listStatus === "loading" ? "animate-spin" : ""
              }`}
          />
        </button>
      </div>
      <div className="grid grid-cols-3 gap-4">
        {folders &&
          folders.length > 0 &&
          folders.map((folder: Folder) => (
            <div
              key={folder.folderId}
              className="block p-6 bg-white border border-gray-200 rounded"
            >
              <FolderDetail folder={folder} onFolderDeleted={fetchData} />
            </div>
          ))}
      </div>
      {listStatus === "idle" && folders.length === 0 && (
        <div className="flex flex-col items-center mt-4">
          <p className="font-bold text-lg">まだなにもありません！</p>
          <p className="mt-1">まずフォルダをアップロードしましょう！</p>
        </div>
      )}
      {listStatus === "loading" && folders.length === 0 && (
        <div className="flex flex-col items-center mt-4">
          <img src={Loading} width={40} />
        </div>
      )}
    </div>
  );
};

export default FolderList;
