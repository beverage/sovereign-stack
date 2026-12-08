import { useEffect, useState } from "react";
import { api, type Appointment, type Slot } from "@praxanto/api-client";
import { useSessionToken, withAuth } from "@praxanto/auth";

function Book() {
  const token = useSessionToken();
  const [slots, setSlots] = useState<Slot[]>([]);
  const [booked, setBooked] = useState<Appointment | null>(null);

  useEffect(() => {
    token().then((t) => api<Slot[]>("/appointments/slots", t)).then(setSlots);
  }, []);

  async function book(slot: Slot) {
    const appointment = await api<Appointment>("/appointments", await token(), {
      method: "POST",
      body: JSON.stringify({ slotId: slot.id }),
    });
    setBooked(appointment);
  }

  if (booked) {
    return <p>Booked with {booked.slot.practitioner} at {booked.slot.startsAt}.</p>;
  }
  return (
    <ul>
      {slots.map((slot) => (
        <li key={slot.id}>
          <button onClick={() => book(slot)}>{slot.practitioner}, {slot.startsAt}</button>
        </li>
      ))}
    </ul>
  );
}

export const BookPage = withAuth(Book);
