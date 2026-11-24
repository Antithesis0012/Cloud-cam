# Cloud-cam
A mobile app that records emergency video straight to the cloud. Video is recorded in 10-second chunks and each chunk is uploaded to S3 as soon as it is saved. The backend merges the chunks into one video, even if the recording was interrupted by bad internet or the phone dying.
