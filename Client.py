from tkinter import *
import tkinter.messagebox as tkMessageBox
from PIL import Image, ImageTk
import socket, threading, os
import io
import time

from RtpPacket import RtpPacket


class Client:
    INIT = 0
    READY = 1
    PLAYING = 2

    SETUP = 0
    PLAY = 1
    PAUSE = 2
    TEARDOWN = 3

    BUFFER_THRESHOLD = 20
    TARGET_FPS = 30
    FRAME_INTERVAL = 1/TARGET_FPS
    MAX_BUFFER_SIZE = 200
    RESUME_THRESHOLD = 150

    def __init__(self, master, serveraddr, serverport, rtpport, filename):
        self.master = master
        self.master.protocol("WM_DELETE_WINDOW", self.handler)
        self.state = self.INIT

        self.createWidgets()
        self.serverAddr = serveraddr
        self.serverPort = int(serverport)
        self.rtpPort = int(rtpport)
        self.fileName = filename
        self.rtspSeq = 0
        self.sessionId = 0
        self.requestSent = -1
        self.teardownAcked = 0
        self.connectToServer()
        self.current_frame_packets = []
        self.started = False

        # BUFFER - STATS ---
        self.frameBuffer = []
        self.fps = 0
        self.frames_in_last_sec = 0
        self.last_stat_time = time.time()
        self.current_timestamp = 0
        self.is_buffer_full_paused = False


    def createWidgets(self):
        """Build GUI."""
        self.setup = Button(self.master, width=15, padx=3, pady=3)
        self.setup["text"] = "Setup"
        self.setup["command"] = self.setupMovie
        self.setup.grid(row=1, column=0, padx=2, pady=2)

        self.start = Button(self.master, width=15, padx=3, pady=3)
        self.start["text"] = "Play"
        self.start["command"] = self.playMovie
        self.start.grid(row=1, column=1, padx=2, pady=2)

        self.pause = Button(self.master, width=15, padx=3, pady=3)
        self.pause["text"] = "Pause"
        self.pause["command"] = self.pauseMovie
        self.pause.grid(row=1, column=2, padx=2, pady=2)

        self.teardown = Button(self.master, width=15, padx=3, pady=3)
        self.teardown["text"] = "Teardown"
        self.teardown["command"] = self.exitClient
        self.teardown.grid(row=1, column=3, padx=2, pady=2)

        self.label = Label(self.master, bg="black")
        self.label.grid(row=0, column=0, columnspan=4, sticky=W + E + N + S, padx=5, pady=5)

        self.statsLabel = Label(self.master, text="State: Idle", font=("Helvetica", 10), fg="white",bg = "black")
        self.statsLabel.grid(row=2, column=0, columnspan=4, sticky=W + E, padx=5, pady=5)

    def setupMovie(self):
        if self.state == self.INIT:
            self.sendRtspRequest(self.SETUP)

    def exitClient(self):
        """Gửi TEARDOWN và chờ Server phản hồi OK mới tắt hẳn"""
        self.is_buffer_full_paused = False
        self.sendRtspRequest(self.TEARDOWN)
        timeout = 0
        while self.teardownAcked == 0:
            time.sleep(0.1)
            timeout += 1
            if timeout > 20:
                print("Server không phản hồi TEARDOWN, buộc thoát ứng dụng.")
                break
        try:
            self.master.destroy()
        except:
            pass
        os._exit(0)

    def pauseMovie(self):
        if self.state == self.PLAYING:
            self.sendRtspRequest(self.PAUSE)
            self.is_buffer_full_paused = False

    def playMovie(self):
        if self.state == self.READY:

            if not self.started:
                threading.Thread(target=self.listenRtp).start()
                threading.Thread(target=self.bufferConsumer).start()
                self.started = True
                self.playEvent = threading.Event()
                self.playEvent.clear()


            self.sendRtspRequest(self.PLAY)


            self.last_stat_time = time.time()
            self.frames_in_last_sec = 0

    def listenRtp(self):
        """Nhận ảnh và lưu vào buffer"""
        while True:
            if len(self.frameBuffer) >= self.MAX_BUFFER_SIZE and not self.is_buffer_full_paused:
                print(f"[AUTO] Buffer đầy ({len(self.frameBuffer)}). Gửi PAUSE cho Server...")
                self.sendRtspRequest(self.PAUSE)
                self.is_buffer_full_paused = True
            try:
                data = self.rtpSocket.recv(65535)
                if data:
                    rtpPacket = RtpPacket()
                    if rtpPacket.decode(data):
                        current_packet_ts = rtpPacket.getTimestamp()

                        if self.current_timestamp != current_packet_ts:
                            if self.current_frame_packets:
                                print("Mất gói tin Marker! Vứt bỏ frame cũ bị lỗi.")
                                self.current_frame_packets = []

                            self.current_timestamp = current_packet_ts

                        self.current_frame_packets.append(rtpPacket.getPayload())

                        if rtpPacket.getMarker() == 1:
                            complete_frame = b"".join(self.current_frame_packets)
                            self.frameBuffer.append(complete_frame)
                            self.current_frame_packets = []

            except socket.timeout:
                continue
            except:
                if self.playEvent.isSet():
                    break
                if self.teardownAcked == 1:
                    try:
                        self.rtpSocket.shutdown(socket.SHUT_RDWR)
                        self.rtpSocket.close()
                    except:
                        pass
                    break

    def bufferConsumer(self):
        """Lấy 'Ảnh' từ Buffer ra để hiển thị"""
        self.master.after(0, lambda: self.statsLabel.configure(text=f"Buffering... 0/{self.BUFFER_THRESHOLD}"))

        while len(self.frameBuffer) < self.BUFFER_THRESHOLD and not self.playEvent.isSet():
            current_buf_len = len(self.frameBuffer)
            self.master.after(0, lambda: self.statsLabel.configure(
                text=f"Buffering... {current_buf_len}/{self.BUFFER_THRESHOLD}"))
            time.sleep(0.033)

            if self.teardownAcked == 1:
                return

        print("Start Playing...")
        timeout_counter = 0
        while not self.playEvent.isSet():
            if self.state != self.PLAYING and not self.is_buffer_full_paused:
                time.sleep(0.05)
                continue
            if self.is_buffer_full_paused and len(self.frameBuffer) <= self.RESUME_THRESHOLD:
                print(f"[AUTO] Buffer đã vơi ({len(self.frameBuffer)}). Gửi PLAY để Server bắn tiếp...")
                self.sendRtspRequest(self.PLAY)
                self.is_buffer_full_paused = False
            start_time = time.time()
            if len(self.frameBuffer) > 0:
                # Lấy frame cũ nhất ra khỏi kho
                frame_data = self.frameBuffer.pop(0)
                self.updateMovie(frame_data)
                timeout_counter = 0
                process_time = time.time() - start_time
                sleep_time = self.FRAME_INTERVAL - process_time
                if sleep_time > 0:
                    time.sleep(sleep_time)
                else:
                    pass
            else:
                timeout_counter+=1
                if timeout_counter > 300:
                    self.master.after(0, lambda: self.statsLabel.configure(text="--- HẾT VIDEO ---"))
                    self.master.after(0, lambda: tkMessageBox.showinfo("Thông báo", "Video đã kết thúc!"))

                    self.playEvent.set()
                    break
                self.master.after(0, lambda: self.statsLabel.configure(text="Buffering (Lag)..."))
                time.sleep(0.005)

            if self.teardownAcked == 1:
                break

    def updateMovie(self, image_data):
        self.frames_in_last_sec += 1


        current_time = time.time()
        if current_time - self.last_stat_time >= 1.0:
            self.fps = self.frames_in_last_sec


            stats_text = f"FPS: {self.fps} | Buffer: {len(self.frameBuffer)}"
            self.master.after(0, lambda: self.statsLabel.configure(text=stats_text))

            self.frames_in_last_sec = 0
            self.last_stat_time = current_time

        try:
            stream = io.BytesIO(image_data)
            img = Image.open(stream)

            screen_width = self.master.winfo_screenwidth()
            screen_height = self.master.winfo_screenheight()


            max_width = screen_width - 50
            max_height = screen_height - 150



            if img.size[0] > max_width or img.size[1] > max_height:
                img.thumbnail((max_width, max_height), Image.NEAREST)
            self.master.after(0, lambda: self.showImage(img))
        except Exception as e:
            pass

    def showImage(self, img):
        try:
            photo = ImageTk.PhotoImage(img)
            self.label.configure(image=photo)
            self.label.image = photo
        except Exception as e:
            pass

    def connectToServer(self):
        self.rtspSocket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self.rtspSocket.connect((self.serverAddr, self.serverPort))
        except:
            tkMessageBox.showwarning('Connection Failed', 'Connection to \'%s\' failed.' % self.serverAddr)

    def sendRtspRequest(self, requestCode):
        if requestCode == self.SETUP and self.state == self.INIT:
            threading.Thread(target=self.recvRtspReply).start()
            self.rtspSeq += 1
            request = "SETUP " + str(self.fileName) + " RTSP/1.0\n" + "CSeq: " + str(
                self.rtspSeq) + "\n" + "Transport: RTP/UDP; client_port= " + str(self.rtpPort)
            self.requestSent = self.SETUP

        elif requestCode == self.PLAY and self.state == self.READY:
            self.rtspSeq += 1
            request = "PLAY " + str(self.fileName) + " RTSP/1.0\n" + "CSeq: " + str(
                self.rtspSeq) + "\n" + "Session: " + str(self.sessionId)
            self.requestSent = self.PLAY

        elif requestCode == self.PAUSE and self.state == self.PLAYING:
            self.rtspSeq += 1
            request = "PAUSE " + str(self.fileName) + " RTSP/1.0\n" + "CSeq: " + str(
                self.rtspSeq) + "\n" + "Session: " + str(self.sessionId)
            self.requestSent = self.PAUSE

        elif requestCode == self.TEARDOWN and not self.state == self.INIT:
            self.rtspSeq += 1
            request = "TEARDOWN " + str(self.fileName) + " RTSP/1.0\n" + "CSeq: " + str(
                self.rtspSeq) + "\n" + "Session: " + str(self.sessionId)
            self.requestSent = self.TEARDOWN
        else:
            return

        self.rtspSocket.send(request.encode())
        print('\nData sent:\n' + request)

    def recvRtspReply(self):
        while True:
            reply = self.rtspSocket.recv(1024)
            if reply:
                self.parseRtspReply(reply.decode("utf-8"))
            if self.requestSent == self.TEARDOWN:
                self.rtspSocket.shutdown(socket.SHUT_RDWR)
                self.rtspSocket.close()
                break

    def parseRtspReply(self, data):
        lines = data.split('\n')
        seqNum = int(lines[1].split(' ')[1])
        if seqNum == self.rtspSeq:
            session = int(lines[2].split(' ')[1])
            if self.sessionId == 0:
                self.sessionId = session
            if self.sessionId == session:
                if int(lines[0].split(' ')[1]) == 200:
                    if self.requestSent == self.SETUP:
                        self.state = self.READY
                        self.openRtpPort()
                    elif self.requestSent == self.PLAY:
                        self.state = self.PLAYING
                    elif self.requestSent == self.PAUSE:
                        self.state = self.READY
                    elif self.requestSent == self.TEARDOWN:
                        self.state = self.INIT
                        self.teardownAcked = 1

    def openRtpPort(self):
        self.rtpSocket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rtpSocket.settimeout(0.5)
        self.rtpSocket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 10*1024*1024)
        try:
            self.rtpSocket.bind(("", self.rtpPort))
        except:
            tkMessageBox.showwarning('Unable to Bind', 'Unable to bind PORT=%d' % self.rtpPort)

    def handler(self):
        self.pauseMovie()
        if tkMessageBox.askokcancel("Quit?", "Are you sure you want to quit?"):
            self.exitClient()
        else:
            self.playMovie()