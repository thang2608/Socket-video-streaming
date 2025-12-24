from random import randint
import threading, socket

from VideoStream import VideoStream
from RtpPacket import RtpPacket
import struct

class ServerWorker:
    SETUP = 'SETUP'
    PLAY = 'PLAY'
    PAUSE = 'PAUSE'
    TEARDOWN = 'TEARDOWN'

    INIT = 0
    READY = 1
    PLAYING = 2
    state = INIT

    OK_200 = 0
    FILE_NOT_FOUND_404 = 1
    CON_ERR_500 = 2


    def __init__(self, clientInfo):
        self.clientInfo = clientInfo
        self.packetCount = 0  # Thêm biến đếm gói tin toàn cục

    def run(self):
        threading.Thread(target=self.recvRtspRequest).start()

    def recvRtspRequest(self):
        """Receive RTSP request from the client."""
        connSocket = self.clientInfo['rtspSocket'][0]
        while True:
            data = connSocket.recv(256)
            if data:
                print("Data received:\n" + data.decode("utf-8"))
                self.processRtspRequest(data.decode("utf-8"))
            else:
                break

    def processRtspRequest(self, data):
        """Process RTSP request sent from the client."""

        request = data.split('\n')
        line1 = request[0].split(' ')
        requestType = line1[0]

        filename = line1[1]

        seq = request[1].split(' ')

        # Process SETUP request
        if requestType == self.SETUP:
            if self.state == self.INIT:
                # Update state
                print("processing SETUP\n")

                try:
                    self.clientInfo['videoStream'] = VideoStream(filename)
                    self.state = self.READY
                except IOError:
                    self.replyRtsp(self.FILE_NOT_FOUND_404, seq[1])

                self.clientInfo['session'] = randint(100000, 999999)

                self.replyRtsp(self.OK_200, seq[1])

                self.clientInfo['rtpPort'] = request[2].split(' ')[3]

        # Process PLAY request
        elif requestType == self.PLAY:
            if self.state == self.READY:
                print("processing PLAY\n")
                self.state = self.PLAYING

                self.clientInfo["rtpSocket"] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

                self.replyRtsp(self.OK_200, seq[1])

                self.clientInfo['event'] = threading.Event()
                self.clientInfo['worker']= threading.Thread(target=self.sendRtp)
                self.clientInfo['worker'].start()

        # Process PAUSE request
        elif requestType == self.PAUSE:
            if self.state == self.PLAYING:
                print("processing PAUSE\n")
                self.state = self.READY

                self.clientInfo['event'].set()

                self.replyRtsp(self.OK_200, seq[1])

        # Process TEARDOWN request
        elif requestType == self.TEARDOWN:
            print("processing TEARDOWN\n")

            self.clientInfo['event'].set()

            self.replyRtsp(self.OK_200, seq[1])

            if 'rtpSocket' in self.clientInfo:
                try:
                    self.clientInfo['rtpSocket'].close()
                except:
                    pass

    def sendRtp(self):
        MAX_PACKET_SIZE = 1400
        address = self.clientInfo['rtspSocket'][1][0]
        port = int(self.clientInfo['rtpPort'])
        while True:
            self.clientInfo['event'].wait(0.025)
            if self.clientInfo['event'].isSet():
                break
            data = self.clientInfo['videoStream'].nextFrame()
            if data:
                frameNumber = self.clientInfo['videoStream'].frameNbr()
                timestamp = frameNumber * 3000 # Timestamp cố định cho toàn bộ frame này
                data_size = len(data)
                if data_size <= MAX_PACKET_SIZE:
                    self.packetCount += 1  # Tăng số thứ tự cho TỪNG mảnh nhỏ
                    rtp_packet = self.makeRtp(data, self.packetCount, 1, timestamp)
                    try:
                        self.clientInfo['rtpSocket'].sendto(
                            rtp_packet,
                            (address, port)
                        )
                    except OSError:
                        break
                else:

                    num_packets = (data_size + MAX_PACKET_SIZE - 1) // MAX_PACKET_SIZE

                    for i in range(num_packets):
                        start = i * MAX_PACKET_SIZE
                        end = min(start + MAX_PACKET_SIZE, data_size)
                        chunk = data[start:end]

                        self.packetCount += 1 # Tăng số thứ tự cho TỪNG mảnh nhỏ

                        marker = 1 if (i == num_packets - 1) else 0

                        rtp_packet = self.makeRtp(chunk, self.packetCount, marker, timestamp)
                        self.clientInfo['rtpSocket'].sendto(
                            rtp_packet,
                            (address, port)
                        )
            else:
                print("Đã hết video.")
                break



    def makeRtp(self, payload, packetCount, marker, timestamp):
        """RTP-packetize the video data."""
        version = 2
        padding = 0
        extension = 0
        cc = 0
        pt = 26
        seqnum = packetCount
        ssrc = 0x12345678
        rtpPacket = RtpPacket()

        rtpPacket.encode(version, padding, extension, cc, seqnum, marker, pt, ssrc, payload, timestamp)

        return rtpPacket.getPacket()

    def replyRtsp(self, code, seq):
        """Send RTSP reply to the client."""
        if code == self.OK_200:
            reply = 'RTSP/1.0 200 OK\nCSeq: ' + seq + '\nSession: ' + str(self.clientInfo['session'])
            connSocket = self.clientInfo['rtspSocket'][0]
            connSocket.send(reply.encode())

        elif code == self.FILE_NOT_FOUND_404:
            print("404 NOT FOUND")
        elif code == self.CON_ERR_500:
            print("500 CONNECTION ERROR")
