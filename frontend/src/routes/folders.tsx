import React, { useState } from "react";
import FolderUploader from "../components/FolderUploader";
import FolderList from "../components/FolderList";

const Folders: React.FC = () => {
  const [folderListKey, setFolderListKey] = useState(1);
  const reloadFolders = () => {
    setTimeout(() => setFolderListKey(Math.random()), 3000);
  }


  return (
    <>
      <FolderUploader onFolderUploaded={reloadFolders} />
      <FolderList key={folderListKey} />
    </>
  );
};

export default Folders;
