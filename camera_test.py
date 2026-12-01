import cv2

cap = cv2.VideoCapture(0)

if not cap.isOpened():
    print("Camera open nahi ho raha!")
    exit()

print("Camera started. Q press karke band karo.")

while True:
    ret, frame = cap.read()

    if not ret:
        print("Camera se frame nahi mil raha!")
        break

    cv2.imshow("Smart Attendance - Camera Test", frame)

    if cv2.waitKey(1) & 0xFF == ord("q"):
        break

cap.release()
cv2.destroyAllWindows()