import cv2
import numpy as np
import screen_brightness_control as sbc
from cvzone.HandTrackingModule import HandDetector
from ctypes import cast, POINTER
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
import pyautogui


# Webcam
cap = cv2.VideoCapture(0)
cap.set(3, 1280) # Set width
cap.set(4, 720)  # Set height

# Hand detector
detector = HandDetector(detectionCon=0.8, maxHands=2)

# --- Constants and Configuration ---
THUMB_TIP_ID = 4
INDEX_TIP_ID = 8
INDEX_MCP_ID = 5  # Index Finger Metacarpophalangeal (base knuckle)
PINKY_MCP_ID = 17 # Pinky Finger Metacarpophalangeal (base knuckle)

# Brightness mapping parameters
MIN_HAND_DIST = 20
MAX_HAND_DIST = 200
MIN_BRIGHTNESS = 0
MAX_BRIGHTNESS = 100
MIN_VOLUME = 0
MAX_VOLUME = 100

# Two-Hand Gesture Constants
JOIN_HANDS_THRESHOLD = 100 # Max distance between hand centers to trigger, in pixels
JOIN_HANDS_COOLDOWN = 30 # Frames to wait between toggles

# Smoothing
SMOOTHING_FACTOR = 0.3
try:
    # Get initial brightness to start the smoothing from a real value
    current_brightness = sbc.get_brightness(display=0)[0]
except IndexError:
    current_brightness = 50  # Default to 50% if we can't get the initial brightness

# Volume Control Initialization
devices = AudioUtilities.GetSpeakers()
interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
volume = cast(interface, POINTER(IAudioEndpointVolume))
vol_range = volume.GetVolumeRange()
min_vol_db = vol_range[0]
max_vol_db = vol_range[1]
try:
    current_volume = np.interp(volume.GetMasterVolumeLevel(), [min_vol_db, max_vol_db], [MIN_VOLUME, MAX_VOLUME])
except Exception:
    current_volume = 50 # Default to 50% if we can't get the initial volume

# Media State
media_playing = True # Assume media is playing initially
join_hands_cooldown_counter = 0

def draw_ui_bar(img, position, value, min_val, max_val, label, bar_color, text_color):
    """Draws a UI bar and text for a given value (brightness or volume)."""
    x, y, w, h = position
    # Bar
    bar_pos = int(np.interp(value, [min_val, max_val], [x, x + w]))
    cv2.rectangle(img, (x, y), (x + w, y + h), bar_color, 3) # Bar outline
    cv2.rectangle(img, (x, y), (bar_pos, y + h), bar_color, cv2.FILLED) # Filled bar

    # Text
    cv2.putText(img, f'{label}: {int(value)}%', (x + w + 20, y + h), cv2.FONT_HERSHEY_SIMPLEX, 1, text_color, 3)

    return img

def is_palm_facing_camera(hand):
    """
    Checks if the palm of the hand is facing the camera.
    This logic assumes the image is horizontally flipped (mirror view).
    """
    lmList = hand["lmList"]
    # Get the x-coordinates of the base of the index and pinky fingers.
    index_mcp_x = lmList[INDEX_MCP_ID][1]
    pinky_mcp_x = lmList[PINKY_MCP_ID][1]

    if hand["type"] == "Right": # Physical right hand appears as a left hand
        return pinky_mcp_x < index_mcp_x
    else: # Physical left hand appears as a right hand
        return pinky_mcp_x > index_mcp_x

def handle_brightness_control(img, hand, detector, current_brightness):
    """Handles brightness control logic for the left hand."""
    try:
        # Get coordinates (x, y) and find distance
        thumb_tip_coords = hand["lmList"][THUMB_TIP_ID][1:]
        index_tip_coords = hand["lmList"][INDEX_TIP_ID][1:]
        length, _, img = detector.findDistance(thumb_tip_coords, index_tip_coords, img=img)

        # Interpolate and smooth brightness
        target_brightness = np.interp(length, [MIN_HAND_DIST, MAX_HAND_DIST], [MIN_BRIGHTNESS, MAX_BRIGHTNESS])
        current_brightness = SMOOTHING_FACTOR * target_brightness + (1 - SMOOTHING_FACTOR) * current_brightness
        sbc.set_brightness(int(current_brightness))

        # Draw visual feedback using the helper function
        img = draw_ui_bar(img, (150, 100, 250, 25), current_brightness, MIN_BRIGHTNESS, MAX_BRIGHTNESS, "Brightness", (0, 255, 0), (0, 255, 0))
    except Exception as e:
        print(f"Error in brightness control: {e}")
    return img, current_brightness

def handle_volume_control(img, hand, detector, current_volume):
    """Handles volume control logic for the right hand."""
    try:
        # Get coordinates and find distance for volume control
        thumb_tip_coords = hand["lmList"][THUMB_TIP_ID][1:]
        index_tip_coords = hand["lmList"][INDEX_TIP_ID][1:]
        length, _, img = detector.findDistance(thumb_tip_coords, index_tip_coords, img=img)

        # Interpolate and smooth volume
        target_volume = np.interp(length, [MIN_HAND_DIST, MAX_HAND_DIST], [MIN_VOLUME, MAX_VOLUME])
        current_volume = SMOOTHING_FACTOR * target_volume + (1 - SMOOTHING_FACTOR) * current_volume
        vol_db = np.interp(current_volume, [MIN_VOLUME, MAX_VOLUME], [min_vol_db, max_vol_db])
        volume.SetMasterVolumeLevel(vol_db, None)

        # Draw visual feedback
        img = draw_ui_bar(img, (150, 150, 250, 25), current_volume, MIN_VOLUME, MAX_VOLUME, "Volume", (255, 0, 0), (255, 0, 0))
    except Exception as e:
        print(f"Error in volume control: {e}")
    return img, current_volume

def handle_two_hand_gestures(img, hands, detector, media_playing, join_hands_cooldown_counter):
    """Handles gestures that require two hands, like joining hands to play/pause."""
    if len(hands) == 2 and join_hands_cooldown_counter == 0:
        hand1, hand2 = hands[0], hands[1]
        center1, center2 = hand1["center"], hand2["center"]

        # Calculate distance between the centers of the two hands
        distance, _, img = detector.findDistance(center1, center2, img=img)

        if distance < JOIN_HANDS_THRESHOLD:
            pyautogui.press('playpause')
            media_playing = not media_playing
            join_hands_cooldown_counter = JOIN_HANDS_COOLDOWN # Start cooldown
    return img, media_playing, join_hands_cooldown_counter

while True:
    success, img = cap.read()
    if not success:
        break
    img = cv2.flip(img, 1) # Flip the image horizontally for a mirror effect

    # Detect hands
    hands, img = detector.findHands(img)

    # Display media status
    status_text = "Playing" if media_playing else "Paused"
    status_color = (0, 255, 0) if media_playing else (0, 0, 255)
    cv2.putText(img, f"Media: {status_text}", (50, 50), cv2.FONT_HERSHEY_SIMPLEX, 1, status_color, 3)
    
    # Handle two-hand gestures
    if hands:
        img, media_playing, join_hands_cooldown_counter = handle_two_hand_gestures(img, hands, detector, media_playing, join_hands_cooldown_counter)

    if join_hands_cooldown_counter > 0:
        join_hands_cooldown_counter -= 1

    if hands:
        for hand in hands:
            # Only process gestures if the palm is facing the camera
            if is_palm_facing_camera(hand):
                if hand["type"] == "Left":
                    img, current_brightness = handle_brightness_control(img, hand, detector, current_brightness)
                elif hand["type"] == "Right":
                    img, current_volume = handle_volume_control(img, hand, detector, current_volume)

    # Show video
    cv2.imshow("Hand Brightness Control", img)
    if cv2.waitKey(1) & 0xFF == ord('q'):
        break

cap.release()
cv2.destroyAllWindows()