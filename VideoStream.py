class VideoStream:
    def __init__(self, filename):
        self.filename = filename
        try:
            self.file = open(filename, 'rb')
        except:
            raise IOError
        self.frameNum = 0
        self.frame_offsets = self.scan_frames()

    def nextFrame(self):
        if self.frameNum >= len(self.frame_offsets):
            return None

        offset, length = self.frame_offsets[self.frameNum]
        self.file.seek(offset)
        data = self.file.read(length)

        self.frameNum += 1
        return data

    def scan_frames(self):
        """Quét toàn bộ file một lần để lưu vị trí bắt đầu/kết thúc của từng frame"""
        offsets = []
        data = self.file.read()

        self.file.seek(0)

        start = 0
        while True:

            start = data.find(b'\xff\xd8', start)
            if start == -1:
                break


            end = data.find(b'\xff\xd9', start)
            if end == -1:
                break

            length = end - start + 2
            offsets.append((start, length))
            start = end + 2

        return offsets
    def frameNbr(self):
        return self.frameNum