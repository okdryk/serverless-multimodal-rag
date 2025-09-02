// FileList.tsx
import { Dialog } from "@headlessui/react";
import { Fragment, useState } from "react";

const FileList = ({ files }: { files: any[] }) => {
    const [isOpen, setIsOpen] = useState(false);

    const openModal = () => setIsOpen(true);
    const closeModal = () => setIsOpen(false);

    return (
        <>
            <button
                onClick={openModal}
                className="text-blue-600 text-medium hover:underline focus:outline-none"
            >
                ファイル一覧
            </button>

            <Dialog as={Fragment} open={isOpen} onClose={closeModal}>
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black bg-opacity-30">
                    <Dialog.Panel className="w-full max-w-md mx-auto rounded bg-white p-6 shadow-lg">
                        <Dialog.Title className="text-lg font-semibold text-gray-800 mb-4">
                            ファイル一覧
                        </Dialog.Title>

                        <div className="max-h-60 overflow-y-auto text-sm text-gray-700 space-y-2">
                            {files && files.length > 0 ? (
                                files
                                    .sort((a, b) => {
                                        const pathCompare = a.subfolderPath.localeCompare(b.subfolderPath);
                                        if (pathCompare !== 0) return pathCompare;
                                        return a.fileName.localeCompare(b.fileName);
                                    })
                                    .map((file) => (
                                        <div
                                            key={file.fileId}
                                            className="border-b py-1"
                                            title={file.fileName}
                                        >
                                            <div className="font-medium truncate">{file.fileName}</div>
                                            <div className="text-gray-500 text-xs truncate">
                                                パス: {file.subfolderPath || "（なし）"}
                                            </div>
                                        </div>
                                    ))
                            ) : (
                                <p className="text-gray-400 text-sm">ファイルがありません</p>
                            )}
                        </div>


                        <div className="mt-4 flex justify-end">
                            <button
                                onClick={closeModal}
                                className="px-4 py-1 text-sm text-white bg-blue-600 hover:bg-blue-700 rounded focus:outline-none"
                            >
                                閉じる
                            </button>
                        </div>
                    </Dialog.Panel>
                </div>
            </Dialog>
        </>
    );
};

export default FileList;
