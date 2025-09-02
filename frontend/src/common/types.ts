export interface Folder {
  userId: string;
  folderId: string;
  folderName: string;
  folderSize: string;
  uploadStatus: string;
  indexStatus: string;
  pages: string;
  chats: Chat[];
  files: CustomFile[];
  created: string;
}

export interface CustomFile {
  fileId: string;
  fileName: string;
  subfolderPath: string;
  fileSize: string;
  status: string;
}

export interface Chat {
  chatId: string;
  folder: Folder;
  messages: Message[];
  created: string;
}

export interface Message {
  content: string;
  role: 'user' | 'assistant';
  chunkDetails?: ChunkDetail[];
  mode: 'generate' | 'retrieve';
  timestamp: string;
}

export interface ChunkDetail {
  score: string;
  s3ObjectKey: string;
  userId: string;
  folderName: string;
  subfolderPath: string;
  fileName: string;
  chunkIndex: number;
  text: string;
}

export interface UploadData {
  uploadFilePath: string;
  presignedUrl: string;
}

export interface UploadDataResponse {
  folderNameSuffix: string;
  uploadDatas: UploadData[];
}

export interface statusResult {
  status: string;
}

export interface FileSystemHandle {
  readonly kind: 'file' | 'directory';
}

export interface FileSystemFileHandle extends FileSystemHandle {
  getFile(): Promise<File>;
}

export interface FileSystemDirectoryHandle extends FileSystemHandle {
  entries(): AsyncIterable<[string, FileSystemHandle]>;
}