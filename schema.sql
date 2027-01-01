-- ===========================================================================
-- Cue Master Snooker Academy - MySQL 8.0+ Schema
-- Single snooker table, 12 one-hour slots (10:00 - 22:00), ₹300 per hour.
-- All tables use InnoDB for row-level locking and foreign key enforcement.
-- ===========================================================================

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 1;

CREATE DATABASE IF NOT EXISTS `cue_master_snooker`
  CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
USE `cue_master_snooker`;

-- ---------------------------------------------------------------------------
-- 1. admin - owner / staff accounts (never store plain-text passwords)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `admin` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `username` VARCHAR(60) NOT NULL,
  `full_name` VARCHAR(120) NOT NULL,
  `email` VARCHAR(160) NULL,
  `password_hash` VARCHAR(255) NOT NULL,
  `role` ENUM('owner', 'staff') NOT NULL DEFAULT 'owner',
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `last_login_at` DATETIME NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_admin_username` (`username`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 2. customers - identified by normalized mobile number
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `customers` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `full_name` VARCHAR(120) NOT NULL,
  `mobile` VARCHAR(20) NOT NULL COMMENT 'Normalized digits, e.g. 919876543210',
  `whatsapp_consent` TINYINT(1) NOT NULL DEFAULT 0,
  `consent_at` DATETIME NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_customer_mobile` (`mobile`),
  KEY `idx_customer_name` (`full_name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 3. bookings - one booking can span 1..12 contiguous one-hour slots
--    cancel_token_hash stores SHA-256 of the private cancellation token.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `bookings` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_ref` VARCHAR(32) NOT NULL,
  `customer_id` INT UNSIGNED NOT NULL,
  `booking_date` DATE NOT NULL,
  `start_hour` TINYINT UNSIGNED NOT NULL,
  `end_hour` TINYINT UNSIGNED NOT NULL COMMENT 'Exclusive, 11..22',
  `duration_hours` TINYINT UNSIGNED NOT NULL,
  `total_amount` INT UNSIGNED NOT NULL DEFAULT 300,
  `status` ENUM('CONFIRMED', 'COMPLETED', 'CANCELLED') NOT NULL DEFAULT 'CONFIRMED',
  `source` ENUM('online', 'walkin', 'owner') NOT NULL DEFAULT 'online',
  `cancel_token_hash` CHAR(64) NOT NULL,
  `notes` VARCHAR(500) NULL,
  `cancelled_at` DATETIME NULL,
  `cancellation_reason` VARCHAR(255) NULL,
  `created_by` INT UNSIGNED NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_booking_ref` (`booking_ref`),
  UNIQUE KEY `uq_cancel_token_hash` (`cancel_token_hash`),
  KEY `idx_booking_date_status` (`booking_date`, `status`),
  KEY `idx_booking_customer` (`customer_id`),
  KEY `idx_booking_created` (`created_at`),
  CONSTRAINT `chk_booking_hours` CHECK (
    `start_hour` >= 10 AND `start_hour` <= 21 AND
    `end_hour` >= 11 AND `end_hour` <= 22 AND
    `end_hour` > `start_hour` AND
    `duration_hours` = `end_hour` - `start_hour`
  ),
  CONSTRAINT `fk_booking_customer` FOREIGN KEY (`customer_id`)
    REFERENCES `customers` (`id`) ON UPDATE CASCADE ON DELETE RESTRICT,
  CONSTRAINT `fk_booking_creator` FOREIGN KEY (`created_by`)
    REFERENCES `admin` (`id`) ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 3b. booking_slots - hard database-level uniqueness per (date, hour).
--     This is what makes double booking impossible even under concurrency.
--     Rows are removed when a booking is cancelled so the slot is released.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `booking_slots` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_id` INT UNSIGNED NOT NULL,
  `booking_date` DATE NOT NULL,
  `hour` TINYINT UNSIGNED NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_date_hour` (`booking_date`, `hour`),
  KEY `idx_booking_slots_booking` (`booking_id`),
  CONSTRAINT `chk_slot_hour` CHECK (`hour` >= 10 AND `hour` <= 21),
  CONSTRAINT `fk_slot_booking` FOREIGN KEY (`booking_id`)
    REFERENCES `bookings` (`id`) ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 4. players - individual names of every player in a booking
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `players` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_id` INT UNSIGNED NOT NULL,
  `player_order` TINYINT UNSIGNED NOT NULL,
  `player_name` VARCHAR(120) NOT NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_booking_player_order` (`booking_id`, `player_order`),
  KEY `idx_player_name` (`player_name`),
  CONSTRAINT `fk_player_booking` FOREIGN KEY (`booking_id`)
    REFERENCES `bookings` (`id`) ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 5. slot_reminders - "Notify Me When Available" waitlist requests
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `slot_reminders` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_date` DATE NOT NULL,
  `hour` TINYINT UNSIGNED NOT NULL,
  `customer_name` VARCHAR(120) NOT NULL,
  `mobile` VARCHAR(20) NOT NULL,
  `whatsapp_consent` TINYINT(1) NOT NULL DEFAULT 1,
  `status` ENUM('PENDING', 'NOTIFIED', 'EXPIRED', 'CANCELLED') NOT NULL DEFAULT 'PENDING',
  `notified_at` DATETIME NULL,
  `note` VARCHAR(255) NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_reminder_slot_mobile` (`booking_date`, `hour`, `mobile`),
  KEY `idx_reminder_lookup` (`booking_date`, `hour`, `status`, `created_at`),
  CONSTRAINT `chk_reminder_hour` CHECK (`hour` >= 10 AND `hour` <= 21)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 6. payments - one payment record per booking; unpaid until owner marks paid
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `payments` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_id` INT UNSIGNED NOT NULL,
  `amount` INT UNSIGNED NOT NULL,
  `status` ENUM('UNPAID', 'PAID') NOT NULL DEFAULT 'UNPAID',
  `method` ENUM('CASH', 'UPI', 'CARD', 'OTHER') NULL,
  `paid_at` DATETIME NULL,
  `recorded_by` INT UNSIGNED NULL,
  `notes` VARCHAR(255) NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_payment_booking` (`booking_id`),
  KEY `idx_payment_status_date` (`status`, `paid_at`),
  CONSTRAINT `fk_payment_booking` FOREIGN KEY (`booking_id`)
    REFERENCES `bookings` (`id`) ON UPDATE CASCADE ON DELETE CASCADE,
  CONSTRAINT `fk_payment_recorder` FOREIGN KEY (`recorded_by`)
    REFERENCES `admin` (`id`) ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 7. blocked_slots - owner blocks an individual hour or closes the whole day
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `blocked_slots` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_date` DATE NOT NULL,
  `hour` TINYINT UNSIGNED NULL COMMENT 'NULL = full-day closure',
  `block_key` VARCHAR(16) GENERATED ALWAYS AS (
    IF(`hour` IS NULL, 'FULL_DAY', CAST(`hour` AS CHAR))
  ) STORED,
  `reason` VARCHAR(255) NULL,
  `created_by` INT UNSIGNED NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_blocked_date_key` (`booking_date`, `block_key`),
  KEY `idx_blocked_date` (`booking_date`),
  CONSTRAINT `chk_blocked_hour` CHECK (`hour` IS NULL OR (`hour` >= 10 AND `hour` <= 21)),
  CONSTRAINT `fk_blocked_creator` FOREIGN KEY (`created_by`)
    REFERENCES `admin` (`id`) ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 8. push_subscriptions - owner browser push notification subscriptions
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `push_subscriptions` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `admin_id` INT UNSIGNED NOT NULL,
  `endpoint` TEXT NOT NULL,
  `p256dh` TEXT NOT NULL,
  `auth` TEXT NOT NULL,
  `user_agent` VARCHAR(255) NULL,
  `device_name` VARCHAR(100) NULL,
  `is_active` TINYINT(1) NOT NULL DEFAULT 1,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_push_admin` (`admin_id`),
  KEY `idx_push_active` (`is_active`),
  CONSTRAINT `fk_push_admin` FOREIGN KEY (`admin_id`)
    REFERENCES `admin` (`id`) ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- ---------------------------------------------------------------------------
-- 8. notification_logs - audit trail of every WhatsApp / simulated message
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `notification_logs` (
  `id` INT UNSIGNED NOT NULL AUTO_INCREMENT,
  `booking_id` INT UNSIGNED NULL,
  `reminder_id` INT UNSIGNED NULL,
  `notification_type` ENUM(
    'BOOKING_CONFIRMATION',
    'BOOKING_CANCELLATION',
    'CANCELLATION_OWNER_ALERT',
    'SLOT_AVAILABLE_REMINDER',
    'PAYMENT_CONFIRMATION',
    'PUSH_BOOKING',
    'PUSH_CANCELLATION',
    'PUSH_MODIFICATION',
    'PUSH_TEST'
  ) NOT NULL,
  `channel` ENUM('WHATSAPP', 'DEV_SIMULATION') NOT NULL,
  `recipient_name` VARCHAR(120) NULL,
  `recipient_mobile` VARCHAR(20) NOT NULL,
  `message` TEXT NOT NULL,
  `status` ENUM('SENT', 'SIMULATED', 'FAILED') NOT NULL,
  `provider_message_id` VARCHAR(120) NULL,
  `error_message` VARCHAR(500) NULL,
  `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_notif_created` (`created_at`),
  KEY `idx_notif_booking` (`booking_id`),
  KEY `idx_notif_reminder` (`reminder_id`),
  CONSTRAINT `fk_notif_booking` FOREIGN KEY (`booking_id`)
    REFERENCES `bookings` (`id`) ON UPDATE CASCADE ON DELETE SET NULL,
  CONSTRAINT `fk_notif_reminder` FOREIGN KEY (`reminder_id`)
    REFERENCES `slot_reminders` (`id`) ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
