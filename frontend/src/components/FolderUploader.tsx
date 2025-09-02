import { useState, useEffect } from "react";
import { post } from "aws-amplify/api";
import { filesize } from "filesize";
import { Dialog, Transition } from '@headlessui/react'
import { Fragment } from 'react'
import { XMarkIcon } from '@heroicons/react/24/solid'
import { UploadData, UploadDataResponse } from "../common/types";
import {
  DocumentIcon,
  CloudArrowUpIcon,
  XCircleIcon,
  ArrowLeftCircleIcon,
} from "@heroicons/react/24/outline";
import { FileSystemDirectoryHandle } from "../common/types";

interface FolderUploaderProps {
  onFolderUploaded?: () => void;
}

const FolderUploader: React.FC<FolderUploaderProps> = ({ onFolderUploaded }) => {
  const [inputStatus, setInputStatus] = useState("idle");
  const [buttonStatus, setButtonStatus] = useState("ready");
  const [filesWithPath, setFilesWithPath] = useState<{ file: File; relativePath: string }[]>([]);
  const [excludedFilesWithPath, setexcludedFilesWithPath] = useState<{ file: File; relativePath: string }[]>([]);
  const [isExcludedOpen, setIsExcludedOpen] = useState(false);
  const [folderSize, setFolderSize] = useState(0);
  const MAX_FILE_SIZE = 1 * 1024 * 1024 * 1024; // 1GB

  useEffect(() => {
    if (filesWithPath.length > 0) {
      setInputStatus("valid");
    } else {
      setInputStatus("idle");
    }
  }, [filesWithPath]);

  const allowedMimeTypes = [
    "text/plain",
    "text/markdown",
    // "text/csv",
    // "text/html",
    "application/pdf",
    // "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    // "application/json"
  ];

  const allowedExtensions = [
    ".md",
    ".txt",
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
  ];

  const handleFolderSelect = async () => {
    try {
      const dirHandle = await (window as any).showDirectoryPicker();
      const newFiles: { file: File; relativePath: string }[] = [];
      const excluded: { file: File; relativePath: string }[] = [];

      const hasAllowedExtension = (filename: string) => {
        return allowedExtensions.some(ext => filename.toLowerCase().endsWith(ext));
      };

      const readFiles = async (dir: FileSystemDirectoryHandle, path = "") => {
        for await (const [name, handle] of dir.entries()) {
          if (handle.kind === "file") {
            const fileHandle = handle as FileSystemFileHandle;
            const file = await fileHandle.getFile();

            // サイズ制限チェック
            if (file.size > MAX_FILE_SIZE) {
              excluded.push({
                file,
                relativePath: dirHandle.name + "/" + path + name,
              });
              continue;
            }

            const isMimeAllowed = allowedMimeTypes.includes(file.type);
            const isTypeEmptyAndExtensionAllowed = file.type === "" && hasAllowedExtension(file.name);

            if (isMimeAllowed || isTypeEmptyAndExtensionAllowed) {
              newFiles.push({ file, relativePath: dirHandle.name + "/" + path + name });
            } else {
              excluded.push({ file, relativePath: dirHandle.name + "/" + path + name });
            }
          } else if (handle.kind === "directory") {
            await readFiles(handle as FileSystemDirectoryHandle, path + name + "/");
          }
        }
      };

      await readFiles(dirHandle);
      setFilesWithPath(newFiles);
      setexcludedFilesWithPath(excluded);
      console.log("選択されたファイル:", newFiles);

      const totalSize = newFiles.reduce((sum, f) => sum + f.file.size, 0);
      setFolderSize(totalSize);
    } catch (err) {
      console.error("フォルダ選択エラー:", err);
    }
  };

  const uploadFile = async () => {
    if (!filesWithPath.length) return;

    setButtonStatus("uploading");

    const fileArray = filesWithPath.map(f => f.file);
    const relativePaths = filesWithPath.map(f => f.relativePath);
    const uploadData = filesWithPath.map(f => ({
      name: f.relativePath,
      size: f.file.size,
    }));
    console.log("アップロードするファイル:", relativePaths);

    let uploadDatas: UploadData[] = [];
    let folderNameSuffix: string = ""; // 同じフォルダ名を使用するためのサフィックス

    try {
      const response = await post({
        apiName: "rag-app",
        path: "/upload/presigned-url",
        options: {
          headers: { "Content-Type": "application/json" },
          body: {
            files: uploadData,
          }
        },
      }).response;

      const json = await response.body.json() as unknown as UploadDataResponse;
      uploadDatas = json.uploadDatas;
      console.log("uploadDatas:", uploadDatas);
      folderNameSuffix = json.folderNameSuffix;
      // uploadFilePaths = uploadDatas.map(data => data.uploadFilePath);

      console.log("folderNameSuffix:", folderNameSuffix);
      console.log("取得したPresigned URLs:", uploadDatas);
    } catch (error) {
      console.error("Failed to get presigned URLs:", error);
      setButtonStatus("error");
      return;
    }

    try {
      await uploadFilesToS3(fileArray, uploadDatas);
      setButtonStatus("success");
      onFolderUploaded?.();
    } catch (error) {
      console.error("One or more files failed to upload:", error);
      setButtonStatus("error");
    }
  };

  const uploadFilesToS3 = async (
    fileArray: File[],
    uploadDatas: UploadData[]
  ) => {
    let uploadCount = 0;
    const failedFiles: string[] = [];

    for (let i = 0; i < fileArray.length; i++) {
      const file = fileArray[i];
      const presignedUrl = uploadDatas[i];

      try {
        await fetch(presignedUrl.presignedUrl, {
          method: "PUT",
          body: file,
          headers: {
            "Content-Type": file.type || "application/octet-stream"
          }
        });
        uploadCount++;
      } catch (error) {
        failedFiles.push(file.name);
        console.error(`Upload failed: ${file.name}`, error);
      }
    }

    if (failedFiles.length > 0) {
      throw new Error(`Failed to upload: ${failedFiles.join(", ")}`);
    }

    console.log(`${uploadCount} files uploaded successfully!`);
  };

  const resetInput = () => {
    setFilesWithPath([]);
    setInputStatus("idle");
    setButtonStatus("ready");
  };

  const folderName = filesWithPath[0]?.relativePath.split("/")[0];

  return (
    <div>
      <h2 className="text-2xl font-bold pb-4">フォルダ追加</h2>
      {inputStatus === "idle" && (
        <div className="flex items-center justify-center w-full">
          <button
            onClick={handleFolderSelect}
            className="flex flex-col items-center justify-center w-full h-64 border-2 border-gray-300 border-dashed rounded-lg cursor-pointer bg-gray-50 hover:bg-gray-100"
          >
            <CloudArrowUpIcon className="w-12 h-12 mb-3 text-gray-400" />
            <p className="mb-2 text-sm text-gray-500">
              <span className="font-semibold">クリックして</span> フォルダを追加
            </p>
            <p className="text-xs text-gray-500">フォルダ内のファイルをアップロードします</p>
          </button>
        </div>
      )}
      {inputStatus === "valid" && (
        <div className="flex items-center justify-center w-full">
          <div className="flex flex-col items-center justify-center w-full h-64 border-2 border-gray-300 border-dashed rounded-lg bg-gray-50">
            <div className="flex flex-row items-center mb-5">
              <DocumentIcon className="w-14 h-14 text-gray-400" />
              <div className="flex flex-col ml-2">
                <p className="font-bold mb-1">{folderName}</p>
                <p>{filesize(folderSize).toString()}</p>
              </div>
            </div>
            <div className="flex flex-row items-center">
              {buttonStatus === "ready" && (
                <>
                  <button
                    onClick={resetInput}
                    type="button"
                    className="inline-flex items-center text-gray-900 bg-white border border-gray-300 hover:bg-gray-100 font-medium rounded-lg px-3 py-2 text-sm mr-2"
                  >
                    <XCircleIcon className="w-5 h-5 mr-1.5" />
                    キャンセル
                  </button>
                  <button
                    onClick={uploadFile}
                    type="button"
                    className="inline-flex items-center bg-violet-900 text-white hover:bg-violet-700 font-medium rounded-lg px-3 py-2 text-sm mr-2"
                  >
                    <CloudArrowUpIcon className="w-5 h-5 mr-1.5" />
                    フォルダアップロード
                  </button>
                </>
              )}
              {buttonStatus === "uploading" && (
                <button
                  disabled
                  type="button"
                  className="inline-flex items-center bg-violet-900 text-white font-medium rounded-lg px-3 py-2 text-sm mr-2"
                >
                  <svg
                    aria-hidden="true"
                    role="status"
                    className="inline w-4 h-4 mr-3 text-white animate-spin"
                    viewBox="0 0 100 101"
                    fill="none"
                    xmlns="http://www.w3.org/2000/svg"
                  >
                    <path
                      d="M100 50.5908C100 78.2051 77.6142 100.591 50 100.591C22.3858 100.591 0 78.2051 0 50.5908C0 22.9766 22.3858 0.59082 50 0.59082C77.6142 0.59082 100 22.9766 100 50.5908ZM9.08144 50.5908C9.08144 73.1895 27.4013 91.5094 50 91.5094C72.5987 91.5094 90.9186 73.1895 90.9186 50.5908C90.9186 27.9921 72.5987 9.67226 50 9.67226C27.4013 9.67226 9.08144 27.9921 9.08144 50.5908Z"
                      fill="#E5E7EB"
                    />
                    <path
                      d="M93.9676 39.0409C96.393 38.4038 97.8624 35.9116 97.0079 33.5539C95.2932 28.8227 92.871 24.3692 89.8167 20.348C85.8452 15.1192 80.8826 10.7238 75.2124 7.41289C69.5422 4.10194 63.2754 1.94025 56.7698 1.05124C51.7666 0.367541 46.6976 0.446843 41.7345 1.27873C39.2613 1.69328 37.813 4.19778 38.4501 6.62326C39.0873 9.04874 41.5694 10.4717 44.0505 10.1071C47.8511 9.54855 51.7191 9.52689 55.5402 10.0491C60.8642 10.7766 65.9928 12.5457 70.6331 15.2552C75.2735 17.9648 79.3347 21.5619 82.5849 25.841C84.9175 28.9121 86.7997 32.2913 88.1811 35.8758C89.083 38.2158 91.5421 39.6781 93.9676 39.0409Z"
                      fill="currentColor"
                    />
                  </svg>
                  アップロード中...
                </button>
              )}
              {buttonStatus === "success" && (
                <button
                  onClick={resetInput}
                  type="button"
                  className="inline-flex items-center text-gray-900 bg-white border border-gray-300 hover:bg-gray-100 font-medium rounded-lg px-3 py-2 text-sm"
                >
                  <ArrowLeftCircleIcon className="w-5 h-5 mr-1.5" />
                  他のファイルをアップロード
                </button>
              )}
            </div>
            {excludedFilesWithPath.length > 0 && (
              <div className="text-sm mt-4">
                <button
                  type="button"
                  onClick={() => setIsExcludedOpen(true)}
                  className="w-full flex justify-between items-center bg-yellow-100 border border-yellow-400 text-yellow-800 rounded-lg px-4 py-2 hover:bg-yellow-200"
                >
                  <span>未対応ファイル ({excludedFilesWithPath.length}件)</span>
                </button>

                {/* モーダル */}
                <Transition show={isExcludedOpen} as={Fragment}>
                  <Dialog as="div" className="relative z-50" onClose={setIsExcludedOpen}>
                    <Transition.Child
                      as={Fragment}
                      enter="ease-out duration-300"
                      enterFrom="opacity-0"
                      enterTo="opacity-100"
                      leave="ease-in duration-200"
                      leaveFrom="opacity-100"
                      leaveTo="opacity-0"
                    >
                      <div className="fixed inset-0 bg-black bg-opacity-25" />
                    </Transition.Child>

                    <div className="fixed inset-0 overflow-y-auto">
                      <div className="flex min-h-full items-center justify-center p-4 text-center">
                        <Transition.Child
                          as={Fragment}
                          enter="ease-out duration-300"
                          enterFrom="opacity-0 scale-95"
                          enterTo="opacity-100 scale-100"
                          leave="ease-in duration-200"
                          leaveFrom="opacity-100 scale-100"
                          leaveTo="opacity-0 scale-95"
                        >
                          <Dialog.Panel className="w-full max-w-md transform overflow-hidden rounded-2xl bg-white p-6 text-left align-middle shadow-xl transition-all">
                            <div className="flex justify-between items-center mb-4">
                              <Dialog.Title as="h3" className="text-lg font-medium text-gray-900">
                                これらのファイルはアップロードされません
                              </Dialog.Title>
                              <button onClick={() => setIsExcludedOpen(false)}>
                                <XMarkIcon className="w-5 h-5 text-gray-500 hover:text-gray-700" />
                              </button>
                            </div>

                            <div className="max-h-64 overflow-y-auto text-sm text-gray-700">
                              <ul className="list-disc list-inside text-xs">
                                {excludedFilesWithPath.map(({ relativePath }) => (
                                  <li key={relativePath}>{relativePath}</li>
                                ))}
                              </ul>
                            </div>

                            <div className="mt-4 text-right">
                              <button
                                onClick={() => setIsExcludedOpen(false)}
                                className="px-4 py-2 bg-gray-200 hover:bg-gray-300 text-sm rounded"
                              >
                                閉じる
                              </button>
                            </div>
                          </Dialog.Panel>
                        </Transition.Child>
                      </div>
                    </div>
                  </Dialog>
                </Transition>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default FolderUploader;
