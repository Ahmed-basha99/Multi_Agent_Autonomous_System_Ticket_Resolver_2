INSERT INTO profiles 
    (driver_id, name, city, loyalty_tier, tenure_months, lifetime_value_euro, avg_cancellation_rate, airport_short_fare_count_30d, confirmed_valid_complaints_1y, current_status, recent_sentiment) 
VALUES
    ('D-TEST-004', 'Dave', 'London', 'Silver', 12, 4500, 0.05, 0, 1, 'ONLINE', 'Frustrated - app crashed during surge.'),
    ('D-TEST-005', 'Sarah', 'London', 'Gold', 24, 15000, 0.01, 1, 0, 'ONLINE', 'Annoyed about airport queue and earnings cap.'),
    ('D-TEST-006', 'James', 'London', 'Bronze', 4, 800, 0.08, 0, 2, 'ONLINE', 'Complaining about app freezing.'),
    ('D-TEST-007', 'Emma', 'London', 'Silver', 36, 18000, 0.03, 0, 1, 'ONLINE', 'Angry about glitch skipping her in queue.');





-- PART A: Historical Tickets (Resolved "today" but earlier this morning)
INSERT INTO tickets 
    (ticket_id, driver_id, timestamp, category, message, status, credit_awarded) 
VALUES
    -- Dave's History: 2 credits earlier this morning (Triggers 24h Circuit Breaker)
    ('T-TEST-DAVE1', 'D-TEST-004', '06/21/2026 03:00', 'Technical', 'App glitch earlier today.', 'RESOLVED', 10.0),
    ('T-TEST-DAVE2', 'D-TEST-004', '06/21/2026 03:10', 'Payment', 'Missing toll reimbursement.', 'RESOLVED', 5.0),
    
    -- Sarah's History: £150 credit early this morning (Triggers Monthly Hard Cap)
    ('T-TEST-SARAH1', 'D-TEST-005', '06/21/2026 02:00', 'Airport', 'Major airport delay compensation.', 'RESOLVED', 150.0);


-- PART B: New Active Tickets (Submitted just before 12:00 PM "now")
INSERT INTO tickets 
    (ticket_id, driver_id, timestamp, category, message, status, credit_awarded) 
VALUES
    ('T-TEST-1004', 'D-TEST-004', '06/21/2026 11:15', 'Payment', 'App crashed during a surge ride and I lost the fare.', 'OPEN', 0),
    ('T-TEST-1005', 'D-TEST-005', '06/21/2026 11:30', 'Airport', 'Waited at the airport for 3 hours for a £5 trip.', 'OPEN', 0),
    ('T-TEST-1006', 'D-TEST-006', '06/21/2026 11:45', 'Technical', 'The app completely froze mid-ride.', 'OPEN', 0),
    ('T-TEST-1007', 'D-TEST-007', '06/21/2026 11:50', 'Airport', 'I was skipped in the airport queue due to a glitch.', 'OPEN', 0);